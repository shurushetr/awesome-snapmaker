import type { SubmitResourceResponse, ValidatedSubmission } from "./types";

const GITHUB_API_BASE = "https://api.github.com";
const GITHUB_API_VERSION = "2022-11-28";
const GITHUB_USER_AGENT = "awesome-snapmaker-submit-worker";
const GITHUB_TIMEOUT_MS = 10000;

const REPO_SLUG_RE = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const INSTALLATION_ID_RE = /^\d+$/;
const APP_ID_RE = /^[A-Za-z0-9._-]+$/;

// ASN.1 DER prefix for PKCS#8 PrivateKeyInfo with rsaEncryption OID (1.2.840.113549.1.1.1).
const RSA_PKCS8_VERSION = new Uint8Array([0x02, 0x01, 0x00]);
const RSA_PKCS8_ALGO_ID = new Uint8Array([
  0x30, 0x0d, 0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x01, 0x05, 0x00,
]);

export class GitHubConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "GitHubConfigError";
  }
}

export class GitHubUpstreamError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "GitHubUpstreamError";
  }
}

function encodeDerLength(length: number): Uint8Array {
  if (length < 0x80) {
    return new Uint8Array([length]);
  }
  const bytes: number[] = [];
  let remaining = length;
  while (remaining > 0) {
    bytes.unshift(remaining & 0xff);
    remaining >>= 8;
  }
  return new Uint8Array([0x80 | bytes.length, ...bytes]);
}

function concatBytes(...arrays: Uint8Array[]): Uint8Array {
  const total = arrays.reduce((sum, arr) => sum + arr.byteLength, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const arr of arrays) {
    out.set(arr, offset);
    offset += arr.byteLength;
  }
  return out;
}

/**
 * Wrap a PKCS#1 RSAPrivateKey DER payload in a PKCS#8 PrivateKeyInfo envelope.
 * WHY: GitHub App private keys download as PKCS#1 by default, while Web Crypto
 * `crypto.subtle.importKey("pkcs8", ...)` requires PKCS#8.
 */
function wrapPkcs1InPkcs8(pkcs1Der: Uint8Array): Uint8Array {
  const privateKeyOctetString = concatBytes(
    new Uint8Array([0x04]),
    encodeDerLength(pkcs1Der.byteLength),
    pkcs1Der,
  );
  const inner = concatBytes(RSA_PKCS8_VERSION, RSA_PKCS8_ALGO_ID, privateKeyOctetString);
  return concatBytes(new Uint8Array([0x30]), encodeDerLength(inner.byteLength), inner);
}

function base64ToBytes(base64: string): Uint8Array {
  const clean = base64.replace(/\s+/g, "");
  if (clean.length === 0 || clean.length % 4 !== 0 || !/^[A-Za-z0-9+/]+=*$/.test(clean)) {
    throw new GitHubConfigError("Invalid PEM base64 encoding.");
  }
  const binary = atob(clean);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

function bytesToBase64Url(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i] ?? 0);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

const PEM_BOUNDARY = "-----";

function extractPemBody(normalizedPem: string, label: string): string | null {
  const header = `${PEM_BOUNDARY}BEGIN ${label}${PEM_BOUNDARY}`;
  const footer = `${PEM_BOUNDARY}END ${label}${PEM_BOUNDARY}`;
  if (!normalizedPem.startsWith(header) || !normalizedPem.endsWith(footer)) {
    return null;
  }
  const inner = normalizedPem.slice(header.length, normalizedPem.length - footer.length).trim();
  if (inner.length === 0 || inner.includes(PEM_BOUNDARY)) {
    return null;
  }
  return inner;
}

function pemToPkcs8Der(pem: string): Uint8Array {
  const normalized = pem.replace(/\\n/g, "\n").trim();
  const pkcs8Body = extractPemBody(normalized, "PRIVATE KEY");
  if (pkcs8Body !== null) {
    return base64ToBytes(pkcs8Body);
  }

  const pkcs1Body = extractPemBody(normalized, "RSA PRIVATE KEY");
  if (pkcs1Body !== null) {
    return wrapPkcs1InPkcs8(base64ToBytes(pkcs1Body));
  }

  throw new GitHubConfigError("GitHub App private key must be PKCS#8 or PKCS#1 RSA PEM.");
}

/**
 * Sign a short-lived RS256 GitHub App JWT using native Web Crypto API.
 * Valid from `now - 60s` to `now + 540s` (under GitHub's 10-minute maximum).
 */
export async function signGitHubAppJwt(
  appId: string,
  privateKeyPem: string,
  nowSec: number = Math.floor(Date.now() / 1000),
): Promise<string> {
  const trimmedAppId = appId.trim();
  if (!APP_ID_RE.test(trimmedAppId)) {
    throw new GitHubConfigError("Invalid GITHUB_APP_ID format.");
  }

  const pkcs8Bytes = pemToPkcs8Der(privateKeyPem);
  let signingKey: CryptoKey;
  try {
    signingKey = await crypto.subtle.importKey(
      "pkcs8",
      pkcs8Bytes,
      { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
      false,
      ["sign"],
    );
  } catch {
    throw new GitHubConfigError("Failed to import GitHub App private key.");
  }

  const encoder = new TextEncoder();
  const headerB64 = bytesToBase64Url(encoder.encode(JSON.stringify({ alg: "RS256", typ: "JWT" })));
  const payloadB64 = bytesToBase64Url(
    encoder.encode(
      JSON.stringify({
        iat: nowSec - 60,
        exp: nowSec + 540,
        iss: trimmedAppId,
      }),
    ),
  );
  const signingInput = `${headerB64}.${payloadB64}`;

  const signature = await crypto.subtle.sign(
    "RSASSA-PKCS1-v1_5",
    signingKey,
    encoder.encode(signingInput),
  );
  const signatureB64 = bytesToBase64Url(new Uint8Array(signature));
  return `${signingInput}.${signatureB64}`;
}

export function parseGitHubRepo(repoSlug: string): { owner: string; repo: string } {
  const trimmed = repoSlug.trim();
  if (!REPO_SLUG_RE.test(trimmed)) {
    throw new GitHubConfigError("Invalid GITHUB_REPO configuration.");
  }
  const parts = trimmed.split("/");
  const owner = parts[0];
  const repo = parts[1];
  if (!owner || !repo) {
    throw new GitHubConfigError("Invalid GITHUB_REPO configuration.");
  }
  return { owner, repo };
}

function githubHeaders(token: string, hasJsonBody: boolean = false): Record<string, string> {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": GITHUB_API_VERSION,
    "User-Agent": GITHUB_USER_AGENT,
  };
  if (hasJsonBody) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

/** Mint a repository-scoped Issues-write installation access token. */
export async function mintInstallationToken(params: {
  appId: string;
  installationId: string;
  privateKeyPem: string;
  repoName: string;
  fetchImpl?: typeof fetch;
}): Promise<string> {
  const installationId = params.installationId.trim();
  if (!INSTALLATION_ID_RE.test(installationId)) {
    throw new GitHubConfigError("Invalid GITHUB_APP_INSTALLATION_ID format.");
  }

  const jwt = await signGitHubAppJwt(params.appId, params.privateKeyPem);
  const fetchFn = params.fetchImpl ?? fetch;
  const url = `${GITHUB_API_BASE}/app/installations/${installationId}/access_tokens`;

  let response: Response;
  try {
    response = await fetchFn(url, {
      method: "POST",
      headers: githubHeaders(jwt, true),
      body: JSON.stringify({
        repositories: [params.repoName],
        permissions: { issues: "write" },
      }),
      signal: AbortSignal.timeout(GITHUB_TIMEOUT_MS),
    });
  } catch {
    throw new GitHubUpstreamError("Unable to reach GitHub authentication API.");
  }

  if (!response.ok) {
    throw new GitHubUpstreamError("GitHub installation token request failed.");
  }

  let data: { token?: unknown };
  try {
    data = (await response.json()) as { token?: unknown };
  } catch {
    throw new GitHubUpstreamError("GitHub authentication API returned invalid JSON.");
  }

  if (typeof data.token !== "string" || data.token.length === 0) {
    throw new GitHubUpstreamError("GitHub installation token missing from response.");
  }
  return data.token;
}

/**
 * Count open web-submitted issues (`source:web`) for the fail-closed circuit breaker.
 */
export async function countOpenWebIssues(params: {
  owner: string;
  repo: string;
  token: string;
  fetchImpl?: typeof fetch;
}): Promise<number> {
  const fetchFn = params.fetchImpl ?? fetch;
  const url = `${GITHUB_API_BASE}/repos/${params.owner}/${params.repo}/issues?state=open&labels=source%3Aweb&per_page=100`;

  let response: Response;
  try {
    response = await fetchFn(url, {
      method: "GET",
      headers: githubHeaders(params.token, false),
      signal: AbortSignal.timeout(GITHUB_TIMEOUT_MS),
    });
  } catch {
    throw new GitHubUpstreamError("Unable to reach GitHub issues API.");
  }

  if (!response.ok) {
    throw new GitHubUpstreamError("GitHub issues queue check failed.");
  }

  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw new GitHubUpstreamError("GitHub issues API returned invalid JSON.");
  }

  if (!Array.isArray(data)) {
    throw new GitHubUpstreamError("GitHub issues API returned an unexpected payload.");
  }

  let count = 0;
  for (const item of data) {
    if (
      typeof item === "object" &&
      item !== null &&
      !Object.prototype.hasOwnProperty.call(item, "pull_request")
    ) {
      count += 1;
    }
  }
  return count;
}

export interface FormattedGitHubIssue {
  title: string;
  body: string;
  labels: [string, string, string];
}

function formatCheckboxes(values: readonly string[]): string {
  return values.map((val) => `- [x] ${val}`).join("\n");
}

/**
 * Format a validated web submission into the exact English `01-submit-resource-en.yml`
 * Markdown structure parsed by `.github/scripts/issue_parser.py`.
 * Contains zero submitter PII (no IP, User-Agent, or email).
 */
export function formatGitHubIssue(submission: ValidatedSubmission): FormattedGitHubIssue {
  const primaryLanguage = submission.language[0] ?? "EN";
  const extraLanguages = submission.language.slice(1);
  const preamble =
    extraLanguages.length > 0
      ? `_Submitted via web form (\`source:web\`). Additional selected languages: ${extraLanguages.join(", ")}._`
      : "_Submitted via web form (`source:web`)._";

  const sections: string[] = [
    preamble,
    "",
    "### Resource Description",
    "",
    submission.description,
    "",
    "### Author Name",
    "",
    submission.author_name,
    "",
    "### Author Link",
    "",
    submission.author_link ?? "_No response_",
    "",
    "### Content Link (Original URL)",
    "",
    submission.original_link,
    "",
    "### Difficulty Level",
    "",
    submission.difficulty ?? "_No response_",
    "",
    "### Cost",
    "",
    submission.cost ?? "_No response_",
    "",
    "### Language",
    "",
    primaryLanguage,
    "",
    "### Machine Type(s)",
    "",
    formatCheckboxes(submission.machine_model),
    "",
    "### Machine Tool Type(s)",
    "",
    formatCheckboxes(submission.machine_tool_type),
    "",
    "### Record Type(s)",
    "",
    formatCheckboxes(submission.category),
    "",
    "### Official Snapmaker Resource?",
    "",
    submission.official ? "Yes" : "No",
    "",
    "### Free Tags",
    "",
    submission.free_tags.length > 0 ? submission.free_tags.join(", ") : "_No response_",
    "",
    "### (Optional) Extra Button 1 - Label",
    "",
    submission.extra_button_1_label ?? "_No response_",
    "",
    "### (Optional) Extra Button 1 - Link",
    "",
    submission.extra_button_1_link ?? "_No response_",
  ];

  return {
    title: `[Resource]: ${submission.title}`,
    body: sections.join("\n"),
    labels: ["new-submission", `lang:${submission.locale}`, "source:web"],
  };
}

/** Create a GitHub Issue for a validated web submission. */
export async function createGitHubIssue(params: {
  owner: string;
  repo: string;
  token: string;
  submission: ValidatedSubmission;
  fetchImpl?: typeof fetch;
}): Promise<SubmitResourceResponse> {
  const fetchFn = params.fetchImpl ?? fetch;
  const formatted = formatGitHubIssue(params.submission);
  const url = `${GITHUB_API_BASE}/repos/${params.owner}/${params.repo}/issues`;

  let response: Response;
  try {
    response = await fetchFn(url, {
      method: "POST",
      headers: githubHeaders(params.token, true),
      body: JSON.stringify(formatted),
      signal: AbortSignal.timeout(GITHUB_TIMEOUT_MS),
    });
  } catch {
    throw new GitHubUpstreamError("Unable to reach GitHub issue creation API.");
  }

  if (!response.ok) {
    throw new GitHubUpstreamError("GitHub issue creation failed.");
  }

  let data: { html_url?: unknown; number?: unknown };
  try {
    data = (await response.json()) as { html_url?: unknown; number?: unknown };
  } catch {
    throw new GitHubUpstreamError("GitHub issue creation returned invalid JSON.");
  }

  if (
    typeof data.number !== "number" ||
    !Number.isInteger(data.number) ||
    data.number <= 0 ||
    typeof data.html_url !== "string" ||
    !data.html_url.startsWith("https://github.com/")
  ) {
    throw new GitHubUpstreamError("GitHub issue response missing expected issue fields.");
  }

  return {
    issueUrl: data.html_url,
    issueNumber: data.number,
  };
}
