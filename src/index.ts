import {
  GitHubConfigError,
  GitHubUpstreamError,
  countOpenWebIssues,
  createGitHubIssue,
  mintInstallationToken,
  parseGitHubRepo,
} from "./_lib/github-app";
import { jsonResponse, problemResponse } from "./_lib/problem";
import { verifyTurnstileToken } from "./_lib/turnstile";
import type { Env } from "./_lib/types";
import {
  MAX_BODY_BYTES,
  hasHoneypotValue,
  readJsonBodyWithCap,
  validateSubmissionPayload,
} from "./_lib/validation";

const DEFAULT_ALLOWED_ORIGIN = "https://awesome-sm-list.xyz";
const DEFAULT_TURNSTILE_HOSTNAME = "awesome-sm-list.xyz";
const DEFAULT_TURNSTILE_ACTION = "submit-resource";
const DEFAULT_GITHUB_REPO = "shurushetr/awesome-snapmaker";
const DEFAULT_MAX_OPEN_WEB_ISSUES = 25;
const CIRCUIT_BREAKER_RETRY_AFTER_SECONDS = "3600";

function isJsonContentType(headerValue: string | null): boolean {
  if (!headerValue) {
    return false;
  }
  const mediaType = headerValue.split(";", 1)[0]?.trim().toLowerCase() ?? "";
  return mediaType === "application/json";
}

function parseMaxOpenIssues(raw: string | undefined): number {
  if (!raw || raw.trim() === "") {
    return DEFAULT_MAX_OPEN_WEB_ISSUES;
  }
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) {
    return DEFAULT_MAX_OPEN_WEB_ISSUES;
  }
  const parsed = Number(trimmed);
  if (!Number.isSafeInteger(parsed) || parsed < 1 || parsed > 100) {
    return DEFAULT_MAX_OPEN_WEB_ISSUES;
  }
  return parsed;
}

/**
 * Core handler for POST /api/submit (exported separately for deterministic testing).
 */
export async function handleSubmitRequest(
  request: Request,
  env: Env,
  fetchImpl: typeof fetch = fetch,
): Promise<Response> {
  // 1. Strict HTTP method enforcement (POST only).
  if (request.method !== "POST") {
    return problemResponse(
      405,
      "Method Not Allowed",
      "Only POST requests are accepted on this endpoint.",
      {
        slug: "method-not-allowed",
        headers: { Allow: "POST" },
      },
    );
  }

  // 2. Strict same-origin & Fetch Metadata CSRF enforcement.
  const allowedOrigin = (env.ALLOWED_ORIGIN ?? DEFAULT_ALLOWED_ORIGIN).trim().replace(/\/+$/, "");
  const originHeader = request.headers.get("Origin");
  if (!originHeader || originHeader !== allowedOrigin) {
    return problemResponse(403, "Forbidden", "Request origin is not permitted.", {
      slug: "forbidden-origin",
    });
  }

  const secFetchSite = request.headers.get("Sec-Fetch-Site");
  if (secFetchSite !== null && secFetchSite.trim().toLowerCase() !== "same-origin") {
    return problemResponse(403, "Forbidden", "Cross-site submission requests are not permitted.", {
      slug: "forbidden-fetch-site",
    });
  }

  // 3. Enforce application/json Content-Type.
  if (!isJsonContentType(request.headers.get("Content-Type"))) {
    return problemResponse(
      415,
      "Unsupported Media Type",
      "Content-Type must be application/json.",
      { slug: "unsupported-media-type" },
    );
  }

  // 4. Hard byte-stream cap (<= 8192 bytes) + JSON object parsing.
  const bodyResult = await readJsonBodyWithCap(request, MAX_BODY_BYTES);
  if (!bodyResult.ok) {
    if (bodyResult.kind === "too_large") {
      return problemResponse(
        413,
        "Payload Too Large",
        `Request body must not exceed ${MAX_BODY_BYTES} bytes.`,
        { slug: "payload-too-large" },
      );
    }
    return problemResponse(400, "Bad Request", bodyResult.detail, {
      slug: "invalid-json",
    });
  }

  // 5. Honeypot check before any schema error details or upstream calls.
  if (hasHoneypotValue(bodyResult.data)) {
    return problemResponse(400, "Bad Request", "Submission rejected.", {
      slug: "bad-request",
    });
  }

  // 6. Strict BOPLA, tag allow-list, syntactic URL, and text sanitization.
  const validated = validateSubmissionPayload(bodyResult.data);
  if (!validated.ok) {
    return problemResponse(
      422,
      "Unprocessable Entity",
      "One or more submission fields failed validation.",
      {
        slug: "validation-error",
        fields: validated.fields,
      },
    );
  }

  // 7. Fail closed if required server-side secrets are not configured.
  const turnstileSecret = env.TURNSTILE_SECRET_KEY?.trim() ?? "";
  const githubAppId = env.GITHUB_APP_ID?.trim() ?? "";
  const githubInstallationId = env.GITHUB_APP_INSTALLATION_ID?.trim() ?? "";
  const githubPrivateKey = env.GITHUB_APP_PRIVATE_KEY?.trim() ?? "";

  if (!turnstileSecret || !githubAppId || !githubInstallationId || !githubPrivateKey) {
    return problemResponse(
      503,
      "Service Unavailable",
      "Submission service is not currently configured.",
      { slug: "service-unavailable" },
    );
  }

  let repoInfo: { owner: string; repo: string };
  try {
    repoInfo = parseGitHubRepo(env.GITHUB_REPO ?? DEFAULT_GITHUB_REPO);
  } catch {
    return problemResponse(
      503,
      "Service Unavailable",
      "Submission service configuration is invalid.",
      { slug: "service-unavailable" },
    );
  }

  // 8. Server-side Cloudflare Turnstile verification (fail-closed).
  const turnstileResult = await verifyTurnstileToken({
    secretKey: turnstileSecret,
    token: validated.data.turnstileToken,
    expectedHostname: env.TURNSTILE_EXPECTED_HOSTNAME ?? DEFAULT_TURNSTILE_HOSTNAME,
    expectedAction: env.TURNSTILE_EXPECTED_ACTION ?? DEFAULT_TURNSTILE_ACTION,
    remoteIp: request.headers.get("CF-Connecting-IP"),
    fetchImpl,
  });

  if (!turnstileResult.ok) {
    const title = turnstileResult.status === 403 ? "Forbidden" : "Bad Gateway";
    const slug =
      turnstileResult.status === 403 ? "turnstile-failed" : "turnstile-upstream-error";
    return problemResponse(turnstileResult.status, title, turnstileResult.detail, { slug });
  }

  // 9. GitHub App RS256 auth, fail-closed circuit breaker, and Issue creation.
  try {
    const installationToken = await mintInstallationToken({
      appId: githubAppId,
      installationId: githubInstallationId,
      privateKeyPem: githubPrivateKey,
      repoName: repoInfo.repo,
      fetchImpl,
    });

    const maxOpenWebIssues = parseMaxOpenIssues(env.MAX_OPEN_WEB_ISSUES);
    const openCount = await countOpenWebIssues({
      owner: repoInfo.owner,
      repo: repoInfo.repo,
      token: installationToken,
      fetchImpl,
    });

    if (openCount >= maxOpenWebIssues) {
      return problemResponse(
        503,
        "Service Unavailable",
        "Web submission queue is currently full. Please try again later or submit via GitHub Issues.",
        {
          slug: "queue-full",
          headers: { "Retry-After": CIRCUIT_BREAKER_RETRY_AFTER_SECONDS },
        },
      );
    }

    const created = await createGitHubIssue({
      owner: repoInfo.owner,
      repo: repoInfo.repo,
      token: installationToken,
      submission: validated.data,
      fetchImpl,
    });

    return jsonResponse(201, created);
  } catch (err) {
    if (err instanceof GitHubConfigError) {
      return problemResponse(
        503,
        "Service Unavailable",
        "Submission service credentials are not properly configured.",
        { slug: "service-unavailable" },
      );
    }
    if (err instanceof GitHubUpstreamError) {
      return problemResponse(
        502,
        "Bad Gateway",
        "Upstream issue tracker is temporarily unavailable. Please retry later.",
        { slug: "github-upstream-error" },
      );
    }
    return problemResponse(
      503,
      "Service Unavailable",
      "Submission service encountered an unexpected error.",
      { slug: "service-unavailable" },
    );
  }
}

/** Route incoming Worker requests (`/api/submit` and RFC 9457 404 fallback). */
export async function handleWorkerRequest(
  request: Request,
  env: Env,
  fetchImpl: typeof fetch = fetch,
): Promise<Response> {
  const { pathname } = new URL(request.url);

  if (pathname === "/api/submit") {
    return handleSubmitRequest(request, env, fetchImpl);
  }

  if (pathname === "/api" || pathname.startsWith("/api/")) {
    return problemResponse(404, "Not Found", "API route not found.", {
      slug: "not-found",
    });
  }

  if (env.ASSETS) {
    return env.ASSETS.fetch(request);
  }

  return problemResponse(404, "Not Found", "Resource not found.", {
    slug: "not-found",
  });
}

const worker: ExportedHandler<Env> = {
  async fetch(request: Request, env: Env): Promise<Response> {
    return handleWorkerRequest(request, env);
  },
};

export default worker;
