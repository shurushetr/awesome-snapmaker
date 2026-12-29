import { beforeAll, describe, expect, it, vi } from "vitest";
import { formatGitHubIssue, signGitHubAppJwt } from "../src/_lib/github-app";
import type { Env, ProblemDetails, SubmitResourceRequest } from "../src/_lib/types";
import { sanitizeText, validateSubmittedUrl } from "../src/_lib/validation";
import worker, { handleSubmitRequest, handleWorkerRequest } from "../src/index";

const ALLOWED_ORIGIN = "https://awesome-sm-list.xyz";
const TEST_APP_ID = "123456";
const TEST_INSTALLATION_ID = "987654";
const TEST_TURNSTILE_SECRET = "test-turnstile-secret-value";
const TEST_GH_INSTALL_TOKEN = "ghs_test_ephemeral_token_value";

interface EphemeralRsaMaterial {
  publicKey: CryptoKey;
  pkcs8Pem: string;
  pkcs1Pem: string;
}

let rsaMaterial: EphemeralRsaMaterial;

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i] ?? 0);
  }
  return btoa(binary);
}

function base64UrlToBytes(input: string): Uint8Array {
  const padded = input.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((input.length + 3) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

function wrapPem(label: string, der: Uint8Array): string {
  const b64 = bytesToBase64(der);
  const lines = b64.match(/.{1,64}/g) ?? [];
  return `-----BEGIN ${label}-----\n${lines.join("\n")}\n-----END ${label}-----`;
}

/** Read ASN.1 DER tag + length header and return content byte slice bounds. */
function readDerElement(
  der: Uint8Array,
  offset: number,
): { tag: number; contentStart: number; contentEnd: number } {
  const tag = der[offset];
  const firstLen = der[offset + 1];
  if (tag === undefined || firstLen === undefined) {
    throw new Error("Truncated DER element");
  }
  if ((firstLen & 0x80) === 0) {
    return { tag, contentStart: offset + 2, contentEnd: offset + 2 + firstLen };
  }
  const numBytes = firstLen & 0x7f;
  let length = 0;
  for (let i = 0; i < numBytes; i += 1) {
    length = (length << 8) | (der[offset + 2 + i] ?? 0);
  }
  const contentStart = offset + 2 + numBytes;
  return { tag, contentStart, contentEnd: contentStart + length };
}

/** Extract the inner PKCS#1 RSAPrivateKey DER from a PKCS#8 PrivateKeyInfo DER. */
function extractPkcs1FromPkcs8(pkcs8Der: Uint8Array): Uint8Array {
  const outerSeq = readDerElement(pkcs8Der, 0);
  const version = readDerElement(pkcs8Der, outerSeq.contentStart);
  const algoId = readDerElement(pkcs8Der, version.contentEnd);
  const privateKeyOctet = readDerElement(pkcs8Der, algoId.contentEnd);
  if (privateKeyOctet.tag !== 0x04) {
    throw new Error("Expected OCTET STRING inside PKCS#8 PrivateKeyInfo");
  }
  return pkcs8Der.slice(privateKeyOctet.contentStart, privateKeyOctet.contentEnd);
}

async function verifyJwtSignature(jwt: string, publicKey: CryptoKey): Promise<{
  header: Record<string, unknown>;
  payload: Record<string, unknown>;
  valid: boolean;
}> {
  const parts = jwt.split(".");
  expect(parts).toHaveLength(3);
  const [headerB64, payloadB64, sigB64] = parts as [string, string, string];
  const decoder = new TextDecoder();
  const header = JSON.parse(decoder.decode(base64UrlToBytes(headerB64))) as Record<
    string,
    unknown
  >;
  const payload = JSON.parse(decoder.decode(base64UrlToBytes(payloadB64))) as Record<
    string,
    unknown
  >;
  const signingInput = new TextEncoder().encode(`${headerB64}.${payloadB64}`);
  const signature = base64UrlToBytes(sigB64);
  const valid = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", publicKey, signature, signingInput);
  return { header, payload, valid };
}

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    ALLOWED_ORIGIN,
    TURNSTILE_SECRET_KEY: TEST_TURNSTILE_SECRET,
    TURNSTILE_EXPECTED_HOSTNAME: "awesome-sm-list.xyz",
    TURNSTILE_EXPECTED_ACTION: "submit-resource",
    GITHUB_APP_ID: TEST_APP_ID,
    GITHUB_APP_INSTALLATION_ID: TEST_INSTALLATION_ID,
    GITHUB_APP_PRIVATE_KEY: rsaMaterial.pkcs8Pem,
    GITHUB_REPO: "shurushetr/awesome-snapmaker",
    MAX_OPEN_WEB_ISSUES: "25",
    ...overrides,
  };
}

function makeValidPayload(
  overrides: Partial<SubmitResourceRequest> = {},
): SubmitResourceRequest {
  return {
    locale: "en",
    turnstileToken: "valid-turnstile-token-abc123",
    website_hp: "",
    title: "Snapmaker Artisan Enclosure Fan Duct",
    description: "A printable airflow adapter that reduces chamber fumes during laser work.",
    original_link: "https://github.com/example-maker/artisan-fan-duct",
    author_name: "Maker Example",
    author_link: "https://github.com/example-maker",
    extra_button_1_label: "Download STL",
    extra_button_1_link: "https://printables.com/model/123456-fan-duct",
    official: false,
    machine_model: ["ARTISAN", "SM_2.0"],
    machine_tool_type: ["FDM", "LASER"],
    category: ["MODS", "DOWNLOAD"],
    language: ["EN"],
    difficulty: "INTERMEDIATE",
    cost: "FREE",
    free_tags: ["enclosure", "cooling"],
    ...overrides,
  };
}

function makeRequest(
  body: unknown,
  options: {
    method?: string;
    origin?: string | null;
    secFetchSite?: string | null;
    contentType?: string | null;
    extraHeaders?: Record<string, string>;
  } = {},
): Request {
  const method = options.method ?? "POST";
  const headers = new Headers();
  if (options.origin !== null) {
    headers.set("Origin", options.origin ?? ALLOWED_ORIGIN);
  }
  if (options.secFetchSite !== null) {
    headers.set("Sec-Fetch-Site", options.secFetchSite ?? "same-origin");
  }
  if (options.contentType !== null) {
    headers.set("Content-Type", options.contentType ?? "application/json; charset=utf-8");
  }
  headers.set("CF-Connecting-IP", "203.0.113.42");
  headers.set("User-Agent", "Mozilla/5.0 TestBrowser");
  if (options.extraHeaders) {
    for (const [k, v] of Object.entries(options.extraHeaders)) {
      headers.set(k, v);
    }
  }

  const init: RequestInit = { method, headers };
  if (method !== "GET" && method !== "HEAD" && body !== undefined) {
    init.body = typeof body === "string" ? body : JSON.stringify(body);
  }
  return new Request(`${ALLOWED_ORIGIN}/api/submit`, init);
}

interface MockUpstreamOptions {
  turnstileResponse?: () => Promise<Response> | Response;
  tokenResponse?: () => Promise<Response> | Response;
  listIssuesResponse?: () => Promise<Response> | Response;
  createIssueResponse?: () => Promise<Response> | Response;
}

interface RecordedCalls {
  turnstileBody?: string;
  githubTokenAuth?: string;
  githubTokenBody?: Record<string, unknown>;
  listIssuesUrl?: string;
  createdIssueBody?: { title: string; body: string; labels: string[] };
  allUrls: string[];
}

function createMockFetch(opts: MockUpstreamOptions = {}): {
  fetchMock: ReturnType<typeof vi.fn<typeof fetch>>;
  recorded: RecordedCalls;
} {
  const recorded: RecordedCalls = { allUrls: [] };

  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    recorded.allUrls.push(url);

    if (url === "https://challenges.cloudflare.com/turnstile/v0/siteverify") {
      recorded.turnstileBody = typeof init?.body === "string" ? init.body : "";
      if (opts.turnstileResponse) {
        return opts.turnstileResponse();
      }
      return new Response(
        JSON.stringify({
          success: true,
          hostname: "awesome-sm-list.xyz",
          action: "submit-resource",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }

    if (url === `https://api.github.com/app/installations/${TEST_INSTALLATION_ID}/access_tokens`) {
      const headers = new Headers(init?.headers);
      recorded.githubTokenAuth = headers.get("Authorization") ?? "";
      recorded.githubTokenBody =
        typeof init?.body === "string"
          ? (JSON.parse(init.body) as Record<string, unknown>)
          : undefined;
      if (opts.tokenResponse) {
        return opts.tokenResponse();
      }
      return new Response(JSON.stringify({ token: TEST_GH_INSTALL_TOKEN }), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      });
    }

    if (url.startsWith("https://api.github.com/repos/shurushetr/awesome-snapmaker/issues?")) {
      recorded.listIssuesUrl = url;
      if (opts.listIssuesResponse) {
        return opts.listIssuesResponse();
      }
      return new Response(JSON.stringify([{ number: 10 }, { number: 11 }]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    if (url === "https://api.github.com/repos/shurushetr/awesome-snapmaker/issues") {
      recorded.createdIssueBody =
        typeof init?.body === "string"
          ? (JSON.parse(init.body) as { title: string; body: string; labels: string[] })
          : undefined;
      if (opts.createIssueResponse) {
        return opts.createIssueResponse();
      }
      return new Response(
        JSON.stringify({
          number: 101,
          html_url: "https://github.com/shurushetr/awesome-snapmaker/issues/101",
        }),
        { status: 201, headers: { "Content-Type": "application/json" } },
      );
    }

    throw new Error(`Unexpected outbound fetch URL: ${url}`);
  });

  return { fetchMock, recorded };
}

beforeAll(async () => {
  const generated = await crypto.subtle.generateKey(
    {
      name: "RSASSA-PKCS1-v1_5",
      modulusLength: 2048,
      publicExponent: new Uint8Array([1, 0, 1]),
      hash: "SHA-256",
    },
    true,
    ["sign", "verify"],
  );
  if (!("privateKey" in generated) || !("publicKey" in generated)) {
    throw new Error("Expected RSA CryptoKeyPair");
  }
  const exported = await crypto.subtle.exportKey("pkcs8", generated.privateKey);
  if (!(exported instanceof ArrayBuffer)) {
    throw new Error("Expected PKCS#8 ArrayBuffer");
  }
  const pkcs8Der = new Uint8Array(exported);
  const pkcs1Der = extractPkcs1FromPkcs8(pkcs8Der);
  rsaMaterial = {
    publicKey: generated.publicKey,
    pkcs8Pem: wrapPem("PRIVATE KEY", pkcs8Der),
    pkcs1Pem: wrapPem("RSA PRIVATE KEY", pkcs1Der),
  };
});

describe("Cloudflare Worker Routing (src/index.ts)", () => {
  it("routes /api/submit via default worker.fetch and rejects non-POST with RFC 9457 405 + Allow: POST", async () => {
    const fetchHandler = worker.fetch;
    if (!fetchHandler) {
      throw new Error("Expected worker.fetch handler");
    }
    const response = await fetchHandler(
      new Request(`${ALLOWED_ORIGIN}/api/submit`, { method: "GET" }) as Parameters<
        typeof fetchHandler
      >[0],
      makeEnv(),
      {} as ExecutionContext,
    );
    expect(response.status).toBe(405);
    expect(response.headers.get("Allow")).toBe("POST");
    expect(response.headers.get("Content-Type")).toContain("application/problem+json");
    const problem = (await response.json()) as ProblemDetails;
    expect(problem.status).toBe(405);
    expect(problem.title).toBe("Method Not Allowed");
  });

  it("returns RFC 9457 404 for unknown /api/* paths without calling upstream APIs", async () => {
    for (const path of ["/api/other", "/api/submit/extra", "/api"]) {
      const { fetchMock } = createMockFetch();
      const response = await handleWorkerRequest(
        new Request(`${ALLOWED_ORIGIN}${path}`, {
          method: "POST",
          headers: {
            Origin: ALLOWED_ORIGIN,
            "Sec-Fetch-Site": "same-origin",
            "Content-Type": "application/json",
          },
          body: "{}",
        }),
        makeEnv(),
        fetchMock,
      );
      expect(response.status).toBe(404);
      expect(response.headers.get("Content-Type")).toContain("application/problem+json");
      const problem = (await response.json()) as ProblemDetails;
      expect(problem.status).toBe(404);
      expect(problem.title).toBe("Not Found");
      expect(fetchMock).not.toHaveBeenCalled();
    }
  });

  it("routes valid POST /api/submit through handleWorkerRequest to 201 Created", async () => {
    const { fetchMock } = createMockFetch();
    const response = await handleWorkerRequest(
      makeRequest(makeValidPayload()),
      makeEnv(),
      fetchMock,
    );
    expect(response.status).toBe(201);
  });

  it("delegates non-/api/* paths to env.ASSETS (serving 404.html) while keeping /api/* RFC 9457 JSON", async () => {
    const assetsFetch = vi.fn(
      async () =>
        new Response("<!DOCTYPE html><h1>Page not found</h1>", {
          status: 404,
          headers: { "Content-Type": "text/html; charset=utf-8" },
        }),
    );
    const envWithAssets = makeEnv({
      ASSETS: { fetch: assetsFetch } as unknown as Fetcher,
    });

    const pageResp = await handleWorkerRequest(
      new Request(`${ALLOWED_ORIGIN}/does-not-exist`, { method: "GET" }),
      envWithAssets,
    );
    expect(assetsFetch).toHaveBeenCalledTimes(1);
    expect(pageResp.status).toBe(404);
    expect(pageResp.headers.get("Content-Type")).toContain("text/html");

    const apiResp = await handleWorkerRequest(
      new Request(`${ALLOWED_ORIGIN}/api/does-not-exist`, { method: "GET" }),
      envWithAssets,
    );
    expect(assetsFetch).toHaveBeenCalledTimes(1);
    expect(apiResp.status).toBe(404);
    expect(apiResp.headers.get("Content-Type")).toContain("application/problem+json");
  });
});

describe("POST /api/submit — Positive & RS256 Auth Flows", () => {
  it("creates a GitHub Issue (201) with verified RS256 JWT, lowercase labels, exact form sections, and zero PII", async () => {
    const { fetchMock, recorded } = createMockFetch();
    const payload = makeValidPayload({
      locale: "ZH-CN",
      language: ["ZH-CN", "EN"],
      official: true,
    });

    const response = await handleSubmitRequest(makeRequest(payload), makeEnv(), fetchMock);
    expect(response.status).toBe(201);
    expect(response.headers.get("Content-Type")).toContain("application/json");
    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");

    const json = (await response.json()) as { issueUrl: string; issueNumber: number };
    expect(json).toEqual({
      issueUrl: "https://github.com/shurushetr/awesome-snapmaker/issues/101",
      issueNumber: 101,
    });

    // Verify RS256 JWT signature cryptographically against the ephemeral public key.
    expect(recorded.githubTokenAuth).toMatch(/^Bearer /);
    const jwt = (recorded.githubTokenAuth ?? "").slice("Bearer ".length);
    const verified = await verifyJwtSignature(jwt, rsaMaterial.publicKey);
    expect(verified.valid).toBe(true);
    expect(verified.header).toEqual({ alg: "RS256", typ: "JWT" });
    expect(verified.payload["iss"]).toBe(TEST_APP_ID);
    expect(
      Number(verified.payload["exp"]) - Number(verified.payload["iat"]),
    ).toBe(600);
    expect(recorded.githubTokenBody).toEqual({
      repositories: ["awesome-snapmaker"],
      permissions: { issues: "write" },
    });

    // Verify lowercase locale & source:web labels and zero PII in GitHub Issue body.
    expect(recorded.createdIssueBody?.labels).toEqual([
      "new-submission",
      "lang:zh-cn",
      "source:web",
    ]);
    expect(recorded.createdIssueBody?.title).toBe(
      "[Resource]: Snapmaker Artisan Enclosure Fan Duct",
    );

    const body = recorded.createdIssueBody?.body ?? "";
    expect(body).toContain("### Resource Description");
    expect(body).toContain("### Author Name");
    expect(body).toContain("### Author Link");
    expect(body).toContain("### Content Link (Original URL)");
    expect(body).toContain("### Difficulty Level");
    expect(body).toContain("### Cost");
    expect(body).toContain("### Language\n\nZH-CN");
    expect(body).toContain("### Machine Type(s)\n\n- [x] ARTISAN\n- [x] SM_2.0");
    expect(body).toContain("### Machine Tool Type(s)\n\n- [x] FDM\n- [x] LASER");
    expect(body).toContain("### Record Type(s)\n\n- [x] MODS\n- [x] DOWNLOAD");
    expect(body).toContain("### Official Snapmaker Resource?\n\nYes");
    expect(body).toContain("### Free Tags\n\nenclosure, cooling");
    expect(body).toContain("### (Optional) Extra Button 1 - Label\n\nDownload STL");
    expect(body).toContain(
      "### (Optional) Extra Button 1 - Link\n\nhttps://printables.com/model/123456-fan-duct",
    );

    // Zero submitter IP, User-Agent, or Turnstile secret leaked into GitHub Issue.
    expect(body).not.toContain("203.0.113.42");
    expect(body).not.toContain("Mozilla/5.0");
    expect(body).not.toContain(TEST_TURNSTILE_SECRET);
  });

  it("supports GitHub's native PKCS#1 RSA PRIVATE KEY PEM directly (multi-line and escaped \\n)", async () => {
    const jwt = await signGitHubAppJwt(TEST_APP_ID, rsaMaterial.pkcs1Pem, 1700000000);
    const verified = await verifyJwtSignature(jwt, rsaMaterial.publicKey);
    expect(verified.valid).toBe(true);
    expect(verified.payload).toEqual({
      iat: 1699999940,
      exp: 1700000540,
      iss: TEST_APP_ID,
    });

    // Also verify end-to-end with single-line \n-escaped PKCS#1 PEM as pasted in secrets UIs.
    const singleLinePkcs1 = rsaMaterial.pkcs1Pem.replace(/\n/g, "\\n");
    const { fetchMock } = createMockFetch();
    const response = await handleSubmitRequest(
      makeRequest(makeValidPayload()),
      makeEnv({ GITHUB_APP_PRIVATE_KEY: singleLinePkcs1 }),
      fetchMock,
    );
    expect(response.status).toBe(201);
  });
});

describe("POST /api/submit — Plane 1 HTTP, Origin, Content-Type, Size & Honeypot Guards", () => {
  it("rejects non-POST methods with RFC 9457 405 and Allow: POST", async () => {
    for (const method of ["GET", "PUT", "DELETE", "PATCH", "OPTIONS"]) {
      const { fetchMock } = createMockFetch();
      const response = await handleSubmitRequest(
        makeRequest(undefined, { method }),
        makeEnv(),
        fetchMock,
      );
      expect(response.status).toBe(405);
      expect(response.headers.get("Allow")).toBe("POST");
      expect(response.headers.get("Content-Type")).toContain("application/problem+json");
      const problem = (await response.json()) as ProblemDetails;
      expect(problem.status).toBe(405);
      expect(fetchMock).not.toHaveBeenCalled();
    }
  });

  it("rejects missing Origin, mismatched Origin, and non-same-origin Sec-Fetch-Site with 403", async () => {
    const cases: Array<Parameters<typeof makeRequest>[1]> = [
      { origin: null },
      { origin: "https://evil.example" },
      { origin: "https://awesome-sm-list.xyz.evil.example" },
      { origin: "http://awesome-sm-list.xyz" },
      { secFetchSite: "cross-site" },
      { secFetchSite: "same-site" },
      { secFetchSite: "none" },
    ];

    for (const opts of cases) {
      const { fetchMock } = createMockFetch();
      const response = await handleSubmitRequest(
        makeRequest(makeValidPayload(), opts),
        makeEnv(),
        fetchMock,
      );
      expect(response.status).toBe(403);
      expect(response.headers.get("Content-Type")).toContain("application/problem+json");
      expect(fetchMock).not.toHaveBeenCalled();
    }
  });

  it("rejects missing or non-JSON Content-Type with 415", async () => {
    for (const ct of [null, "text/plain", "application/x-www-form-urlencoded", "multipart/form-data"]) {
      const { fetchMock } = createMockFetch();
      const response = await handleSubmitRequest(
        makeRequest(makeValidPayload(), { contentType: ct }),
        makeEnv(),
        fetchMock,
      );
      expect(response.status).toBe(415);
      expect(response.headers.get("Content-Type")).toContain("application/problem+json");
      expect(fetchMock).not.toHaveBeenCalled();
    }
  });

  it("rejects bodies exceeding 8192 bytes with 413 even when streamed without Content-Length", async () => {
    const { fetchMock } = createMockFetch();
    const oversizedPayload = JSON.stringify({
      ...makeValidPayload(),
      description: "A".repeat(9000),
    });

    // Case A: standard body
    const resA = await handleSubmitRequest(makeRequest(oversizedPayload), makeEnv(), fetchMock);
    expect(resA.status).toBe(413);
    expect(resA.headers.get("Content-Type")).toContain("application/problem+json");

    // Case B: chunked ReadableStream with NO Content-Length header
    const encoded = new TextEncoder().encode(oversizedPayload);
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoded.slice(0, 4096));
        controller.enqueue(encoded.slice(4096, 8192));
        controller.enqueue(encoded.slice(8192));
        controller.close();
      },
    });
    const streamInit: RequestInit & { duplex: "half" } = {
      method: "POST",
      headers: {
        Origin: ALLOWED_ORIGIN,
        "Sec-Fetch-Site": "same-origin",
        "Content-Type": "application/json",
      },
      body: stream,
      duplex: "half",
    };
    const streamedRequest = new Request(`${ALLOWED_ORIGIN}/api/submit`, streamInit);

    const resB = await handleSubmitRequest(streamedRequest, makeEnv(), fetchMock);
    expect(resB.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects malformed JSON and non-object JSON with 400", async () => {
    for (const raw of ["{not-json", "[]", '"string"', ""]) {
      const { fetchMock } = createMockFetch();
      const response = await handleSubmitRequest(makeRequest(raw), makeEnv(), fetchMock);
      expect(response.status).toBe(400);
      expect(response.headers.get("Content-Type")).toContain("application/problem+json");
      expect(fetchMock).not.toHaveBeenCalled();
    }
  });

  it("rejects populated website_hp honeypot with 400 before calling Turnstile or GitHub", async () => {
    const { fetchMock } = createMockFetch();
    const response = await handleSubmitRequest(
      makeRequest(makeValidPayload({ website_hp: "https://spam-bot.example" })),
      makeEnv(),
      fetchMock,
    );
    expect(response.status).toBe(400);
    expect(response.headers.get("Content-Type")).toContain("application/problem+json");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("POST /api/submit — Plane 2/3 BOPLA, Tag Allow-Lists, URL SSRF/Exec & Sanitization", () => {
  it("rejects unknown BOPLA keys (including __proto__) and invalid tags with 422", async () => {
    const { fetchMock } = createMockFetch();
    const rawJsonWithProto = JSON.stringify({
      ...makeValidPayload(),
      role: "admin",
      approved: true,
    }).replace("{", '{"__proto__":{"polluted":true},');

    const response = await handleSubmitRequest(
      makeRequest(rawJsonWithProto),
      makeEnv(),
      fetchMock,
    );
    expect(response.status).toBe(422);
    const problem = (await response.json()) as ProblemDetails;
    expect(problem.fields?.["role"]).toBeDefined();
    expect(problem.fields?.["approved"]).toBeDefined();
    expect(problem.fields?.["__proto__"]).toBeDefined();
    expect(({} as Record<string, unknown>)["polluted"]).toBeUndefined();
    expect(fetchMock).not.toHaveBeenCalled();

    // Invalid tags, unsupported locale, non-boolean official, unpaired extra button
    const invalidFieldsPayload = {
      ...makeValidPayload(),
      locale: "xx-invalid",
      machine_model: ["FAKE_MACHINE"],
      machine_tool_type: ["PLASMA"],
      category: ["UNKNOWN"],
      language: ["KLINGON"],
      difficulty: "IMPOSSIBLE",
      cost: "BITCOIN",
      official: "yes",
      extra_button_1_label: "",
      extra_button_1_link: "https://example.com/file.stl",
      free_tags: ["valid", "has,comma"],
    };
    const res2 = await handleSubmitRequest(
      makeRequest(invalidFieldsPayload),
      makeEnv(),
      fetchMock,
    );
    expect(res2.status).toBe(422);
    const problem2 = (await res2.json()) as ProblemDetails;
    expect(problem2.fields?.["locale"]).toBeDefined();
    expect(problem2.fields?.["machine_model"]).toBeDefined();
    expect(problem2.fields?.["machine_tool_type"]).toBeDefined();
    expect(problem2.fields?.["category"]).toBeDefined();
    expect(problem2.fields?.["language"]).toBeDefined();
    expect(problem2.fields?.["difficulty"]).toBeDefined();
    expect(problem2.fields?.["cost"]).toBeDefined();
    expect(problem2.fields?.["official"]).toBeDefined();
    expect(problem2.fields?.["extra_button_1_label"]).toBeDefined();
    expect(problem2.fields?.["free_tags"]).toBeDefined();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects dangerous schemes, private/metadata IPs, credentials, and executable URLs with 422 and zero outbound fetches", async () => {
    const dangerousUrls = [
      "javascript:alert(1)",
      "data:text/html,<script>alert(1)</script>",
      "file:///etc/passwd",
      "ftp://example.com/file.stl",
      "http://127.0.0.1/admin",
      "http://169.254.169.254/latest/meta-data/",
      `https://${["10", "0", "0", "1"].join(".")}/internal`,
      "https://[::1]/loopback",
      "https://[::ffff:127.0.0.1]/mapped",
      "http://2130706433/decimal-ip",
      "http://0x7f000001/hex-ip",
      "http://127.1/shorthand-ip",
      "http://0177.0.0.1/octal-ip",
      "http://0x7f.0.0.1/mixed-hex-ip",
      "https://localhost/dev",
      "https://localhost./dev",
      "https://sub.localhost/dev",
      `https://${["printer", "local"].join(".")}/api`,
      `https://${["service", "internal"].join(".")}/hook`,
      `https://${["router", "lan"].join(".")}/status`,
      "https://user:pass@github.com/repo",
      "https://user@github.com/repo",
      "https://example.com/setup.exe",
      "https://example.com/setup.EXE/",
      "https://example.com/installer.msi?download=1",
      "https://example.com/script.bat",
      "https://example.com/script.cmd",
      "https://example.com/dos.com",
      "https://example.com/saver.scr",
      "https://example.com/link.pif",
      "https://example.com/macro.vbs",
      "https://example.com/payload.js",
      "https://example.com/script.ps1#top",
      "https://example.com/install.sh",
      "https://example.com/app.jar",
      "https://example.com/package.dmg",
      "https://example.com/package.pkg",
      "https://example.com/app.apk",
      "https://example.com/pkg.deb",
      "https://example.com/pkg.rpm",
      "https://example.com/tool.appimage",
      "https://example.com/image.iso",
      "https://example.com/payload%2eexe",
    ];

    for (const badUrl of dangerousUrls) {
      expect(validateSubmittedUrl(badUrl).ok, `Expected rejection for ${badUrl}`).toBe(false);
    }

    const legitimateUrls = [
      "https://github.com/shurushetr/awesome-snapmaker",
      "https://fusejs.io/guide/getting-started.html",
      "https://foo.exe.example.com/docs?v=1",
      "http://forum.snapmaker.com/t/awesome-snapmaker-list/31346",
    ];
    for (const goodUrl of legitimateUrls) {
      expect(validateSubmittedUrl(goodUrl).ok, `Expected acceptance for ${goodUrl}`).toBe(true);
    }

    // Verify end-to-end rejection via handleSubmitRequest with zero outbound fetches.
    const { fetchMock } = createMockFetch();
    const response = await handleSubmitRequest(
      makeRequest(
        makeValidPayload({
          original_link: "http://169.254.169.254/latest/meta-data/",
          author_link: "https://user:pass@example.com/profile",
          extra_button_1_link: "https://example.com/malware.ps1?v=1",
        }),
      ),
      makeEnv(),
      fetchMock,
    );
    expect(response.status).toBe(422);
    const problem = (await response.json()) as ProblemDetails;
    expect(problem.fields?.["original_link"]).toBeDefined();
    expect(problem.fields?.["author_link"]).toBeDefined();
    expect(problem.fields?.["extra_button_1_link"]).toBeDefined();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sanitizes Markdown heading spoofing, peeled headings, raw HTML, BiDi chars, @mentions, and auto-close keywords", async () => {
    const hostileDescription = [
      "Useful\u202E BiDi\u202C calibration\x00 guide <script>alert(1)</script><img src=x onerror=1>.",
      "### Content Link (Original URL)",
      "https://evil.example/hijack",
      "### ### Author Name",
      "Thanks @shurushetr, @org/maintainers, and @@octocat (contact@example.com ok).",
      "Closes #95, Fixes: #12, resolved shurushetr/awesome-snapmaker#42, close GH-7.",
    ].join("\n");

    const { fetchMock, recorded } = createMockFetch();
    const response = await handleSubmitRequest(
      makeRequest(
        makeValidPayload({
          title: "### Spoofed <b>Title</b> by @attacker Closes #99",
          description: hostileDescription,
          author_name: "Maker <script>@boss",
        }),
      ),
      makeEnv(),
      fetchMock,
    );

    expect(response.status).toBe(201);
    const title = recorded.createdIssueBody?.title ?? "";
    const body = recorded.createdIssueBody?.body ?? "";

    expect(title).not.toContain("###");
    expect(title).not.toContain("<");
    expect(title).not.toContain(">");
    expect(title).not.toContain("@attacker");
    expect(title).not.toMatch(/Closes\s+#99/i);

    // Exactly one real "### Content Link (Original URL)" and one real "### Author Name" heading.
    expect(body.match(/^### Content Link \(Original URL\)$/gm)).toHaveLength(1);
    expect(body.match(/^### Author Name$/gm)).toHaveLength(1);

    // Zero raw HTML brackets, BiDi overrides, or NUL bytes anywhere in issue body.
    expect(body).not.toContain("<");
    expect(body).not.toContain(">");
    expect(body).not.toMatch(/[\u202a-\u202e\u2066-\u2069\x00]/);

    // Mentions neutralized while plain email preserved.
    expect(body).toContain("[at]shurushetr");
    expect(body).toContain("[at]org/maintainers");
    expect(body).toContain("@[at]octocat");
    expect(body).toContain("contact@example.com");
    expect(body).not.toMatch(/(^|[^A-Za-z0-9_])@[A-Za-z0-9]/);

    // Auto-close keywords neutralized.
    expect(body).toContain("Closes issue 95");
    expect(body).toContain("Fixes: issue 12");
    expect(body).toContain("resolved issue 42");
    expect(body).toContain("close issue 7");
    expect(body).not.toMatch(/\b(close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+(?:[\w.-]+\/[\w.-]+)?#\d+/i);

    // Unit-check sanitizeText peeling resistance directly.
    expect(sanitizeText("  ### ## # Forged Section", true)).toBe("Forged Section");
    expect(formatGitHubIssue({
      locale: "en",
      turnstileToken: "tok",
      title: "Test Resource",
      description: "Clean description text.",
      original_link: "https://example.com/resource",
      author_name: "Author",
      official: false,
      machine_model: ["U1"],
      machine_tool_type: ["FDM"],
      category: ["ARTICLE"],
      language: ["EN"],
      free_tags: [],
    }).body).toContain("### Author Link\n\n_No response_");
  });

  it("enforces minimum lengths after sanitization so stripped HTML/heading payloads fail with 422", async () => {
    const { fetchMock } = createMockFetch();
    const response = await handleSubmitRequest(
      makeRequest(
        makeValidPayload({
          title: "### <<<>>>",
          description: "###    <<<>>>\u202E\u202C   ",
          author_name: "<><>",
        }),
      ),
      makeEnv(),
      fetchMock,
    );
    expect(response.status).toBe(422);
    const problem = (await response.json()) as ProblemDetails;
    expect(problem.fields?.["title"]).toBeDefined();
    expect(problem.fields?.["description"]).toBeDefined();
    expect(problem.fields?.["author_name"]).toBeDefined();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("POST /api/submit — Turnstile & GitHub Fail-Closed Security Gates", () => {
  it("rejects Turnstile success=false, hostname mismatch, and action mismatch with 403", async () => {
    const failures = [
      { success: false, hostname: "awesome-sm-list.xyz", action: "submit-resource" },
      { success: true, hostname: "attacker.example", action: "submit-resource" },
      { success: true, hostname: "awesome-sm-list.xyz", action: "other-action" },
    ];

    for (const turnstilePayload of failures) {
      const { fetchMock, recorded } = createMockFetch({
        turnstileResponse: () =>
          new Response(JSON.stringify(turnstilePayload), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
      });
      const response = await handleSubmitRequest(
        makeRequest(makeValidPayload()),
        makeEnv(),
        fetchMock,
      );
      expect(response.status).toBe(403);
      expect(response.headers.get("Content-Type")).toContain("application/problem+json");
      expect(recorded.allUrls).toEqual([
        "https://challenges.cloudflare.com/turnstile/v0/siteverify",
      ]);
    }
  });

  it("fails closed with 502 when Turnstile returns 500 or throws a network error", async () => {
    const { fetchMock: fetch500, recorded: rec500 } = createMockFetch({
      turnstileResponse: () => new Response("Internal Server Error", { status: 500 }),
    });
    const res500 = await handleSubmitRequest(makeRequest(makeValidPayload()), makeEnv(), fetch500);
    expect(res500.status).toBe(502);
    expect(res500.headers.get("Content-Type")).toContain("application/problem+json");
    expect(rec500.allUrls).toHaveLength(1);

    const { fetchMock: fetchErr } = createMockFetch({
      turnstileResponse: () => Promise.reject(new Error("ECONNRESET")),
    });
    const resErr = await handleSubmitRequest(makeRequest(makeValidPayload()), makeEnv(), fetchErr);
    expect(resErr.status).toBe(502);
    const problem = (await resErr.json()) as ProblemDetails;
    expect(problem.detail).not.toContain("ECONNRESET");
  });

  it("trips open-issue circuit breaker at >= 25 open source:web issues with 503 and Retry-After: 3600", async () => {
    const openIssues = Array.from({ length: 25 }, (_, i) => ({ number: i + 1 }));
    const { fetchMock, recorded } = createMockFetch({
      listIssuesResponse: () =>
        new Response(JSON.stringify(openIssues), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    });

    const response = await handleSubmitRequest(
      makeRequest(makeValidPayload()),
      makeEnv(),
      fetchMock,
    );
    expect(response.status).toBe(503);
    expect(response.headers.get("Retry-After")).toBe("3600");
    expect(response.headers.get("Content-Type")).toContain("application/problem+json");
    expect(recorded.createdIssueBody).toBeUndefined();
  });

  it("ignores pull_request items when counting open source:web issues", async () => {
    const openItems = [
      ...Array.from({ length: 24 }, (_, i) => ({ number: i + 1 })),
      { number: 99, pull_request: { url: "https://api.github.com/repos/x/y/pulls/99" } },
      { number: 100, pull_request: { url: "https://api.github.com/repos/x/y/pulls/100" } },
    ];
    const { fetchMock } = createMockFetch({
      listIssuesResponse: () =>
        new Response(JSON.stringify(openItems), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    });

    const response = await handleSubmitRequest(
      makeRequest(makeValidPayload()),
      makeEnv(),
      fetchMock,
    );
    expect(response.status).toBe(201);
  });

  it("fails closed with 502 on GitHub API 500 errors and 503 on missing/invalid secrets", async () => {
    // GitHub token endpoint 500
    const { fetchMock: fetchTok500 } = createMockFetch({
      tokenResponse: () => new Response("server error", { status: 500 }),
    });
    const resTok = await handleSubmitRequest(
      makeRequest(makeValidPayload()),
      makeEnv(),
      fetchTok500,
    );
    expect(resTok.status).toBe(502);

    // GitHub issues list (circuit breaker) 500
    const { fetchMock: fetchList500, recorded: recList500 } = createMockFetch({
      listIssuesResponse: () => new Response("server error", { status: 500 }),
    });
    const resList = await handleSubmitRequest(
      makeRequest(makeValidPayload()),
      makeEnv(),
      fetchList500,
    );
    expect(resList.status).toBe(502);
    expect(recList500.createdIssueBody).toBeUndefined();

    // GitHub issue creation 500
    const { fetchMock: fetchCreate500 } = createMockFetch({
      createIssueResponse: () => new Response("server error", { status: 500 }),
    });
    const resCreate = await handleSubmitRequest(
      makeRequest(makeValidPayload()),
      makeEnv(),
      fetchCreate500,
    );
    expect(resCreate.status).toBe(502);

    // Missing required secrets -> 503 fail-closed
    const { fetchMock: fetchMissing } = createMockFetch();
    const resMissing = await handleSubmitRequest(
      makeRequest(makeValidPayload()),
      makeEnv({ TURNSTILE_SECRET_KEY: "" }),
      fetchMissing,
    );
    expect(resMissing.status).toBe(503);
    expect(fetchMissing).not.toHaveBeenCalled();

    // Corrupted private key PEM -> 503 fail-closed with zero key material leaked
    const { fetchMock: fetchBadPem } = createMockFetch();
    const resBadPem = await handleSubmitRequest(
      makeRequest(makeValidPayload()),
      makeEnv({ GITHUB_APP_PRIVATE_KEY: "not-a-valid-pem" }),
      fetchBadPem,
    );
    expect(resBadPem.status).toBe(503);
    const pemProblem = (await resBadPem.json()) as ProblemDetails;
    expect(pemProblem.detail).not.toContain("not-a-valid-pem");
  });
});
