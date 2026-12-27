import {
  ALLOWED_CATEGORIES,
  ALLOWED_COSTS,
  ALLOWED_DIFFICULTIES,
  ALLOWED_LANGUAGES,
  ALLOWED_LOCALES,
  ALLOWED_MACHINE_MODELS,
  ALLOWED_MACHINE_TOOL_TYPES,
  type AllowedCategory,
  type AllowedCost,
  type AllowedDifficulty,
  type AllowedLanguage,
  type AllowedLocale,
  type AllowedMachineModel,
  type AllowedMachineToolType,
} from "./generated-schema";
import type { ValidatedSubmission } from "./types";

export const MAX_BODY_BYTES = 8192;
const MAX_URL_LENGTH = 500;
const MAX_TURNSTILE_TOKEN_LENGTH = 2048;

const ALLOWED_REQUEST_KEYS: ReadonlySet<string> = new Set([
  "locale",
  "turnstileToken",
  "website_hp",
  "title",
  "description",
  "original_link",
  "author_name",
  "author_link",
  "extra_button_1_label",
  "extra_button_1_link",
  "official",
  "machine_model",
  "machine_tool_type",
  "category",
  "language",
  "difficulty",
  "cost",
  "free_tags",
]);

const LOCALE_SET: ReadonlySet<string> = new Set(ALLOWED_LOCALES);
const MACHINE_MODEL_SET: ReadonlySet<string> = new Set(ALLOWED_MACHINE_MODELS);
const TOOL_TYPE_SET: ReadonlySet<string> = new Set(ALLOWED_MACHINE_TOOL_TYPES);
const CATEGORY_SET: ReadonlySet<string> = new Set(ALLOWED_CATEGORIES);
const LANGUAGE_SET: ReadonlySet<string> = new Set(ALLOWED_LANGUAGES);
const DIFFICULTY_SET: ReadonlySet<string> = new Set(ALLOWED_DIFFICULTIES);
const COST_SET: ReadonlySet<string> = new Set(ALLOWED_COSTS);

const FORBIDDEN_HOST_SUFFIXES: readonly string[] = [
  ".localhost",
  ".local",
  ".internal",
  ".lan",
  ".home.arpa",
  ".localdomain",
];

const FORBIDDEN_EXECUTABLE_EXTENSIONS: readonly string[] = [
  ".exe",
  ".msi",
  ".bat",
  ".cmd",
  ".com",
  ".scr",
  ".pif",
  ".vbs",
  ".js",
  ".ps1",
  ".sh",
  ".jar",
  ".dmg",
  ".pkg",
  ".apk",
  ".deb",
  ".rpm",
  ".appimage",
  ".iso",
];

const DNS_LABEL_RE = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const NUMERIC_OR_HEX_HOST_RE =
  /^(?:0x[0-9a-f]+|0[0-7]+|\d+)(?:\.(?:0x[0-9a-f]+|0[0-7]+|\d+))*$/i;
const DOTTED_IPV4_RE = /^\d{1,3}(?:\.\d{1,3}){3}$/;
const ASCII_CTRL_OR_WS_RE = /[\x00-\x1f\x7f\s]/;
const BIDI_AND_BOM_RE = /[\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c\ufeff]/g;
const MULTILINE_CTRL_RE = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g;
const SINGLELINE_CTRL_RE = /[\x00-\x1f\x7f]/g;
const LEADING_HEADING_RE = /^\s*#{1,6}(?:\s+|$)/;
const MENTION_RE =
  /(^|[^A-Za-z0-9_])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\/[A-Za-z0-9._-]+)?)/g;
const AUTOCLOSE_RE =
  /\b(close[sd]?|fix(?:e[sd])?|resolve[sd]?)(:?\s+)(?:(?:[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)?#|gh-)(\d+)\b/gi;

export type BodyReadResult =
  | { ok: true; data: Record<string, unknown> }
  | { ok: false; kind: "too_large" }
  | { ok: false; kind: "invalid_json"; detail: string };

/**
 * Stream and parse a JSON object request body with a hard byte ceiling.
 * Never trusts Content-Length alone so chunked bodies cannot bypass the cap.
 */
export async function readJsonBodyWithCap(
  request: Request,
  maxBytes: number = MAX_BODY_BYTES,
): Promise<BodyReadResult> {
  const declaredLength = request.headers.get("Content-Length");
  if (declaredLength !== null) {
    const trimmed = declaredLength.trim();
    if (/^\d+$/.test(trimmed) && Number(trimmed) > maxBytes) {
      return { ok: false, kind: "too_large" };
    }
  }

  if (request.body === null) {
    return { ok: false, kind: "invalid_json", detail: "Request body is required." };
  }

  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let totalBytes = 0;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      if (value) {
        totalBytes += value.byteLength;
        if (totalBytes > maxBytes) {
          await reader.cancel().catch(() => undefined);
          return { ok: false, kind: "too_large" };
        }
        chunks.push(value);
      }
    }
  } catch {
    return { ok: false, kind: "invalid_json", detail: "Unable to read request body." };
  }

  if (totalBytes === 0) {
    return { ok: false, kind: "invalid_json", detail: "Request body must not be empty." };
  }

  const combined = new Uint8Array(totalBytes);
  let offset = 0;
  for (const chunk of chunks) {
    combined.set(chunk, offset);
    offset += chunk.byteLength;
  }

  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(combined);
  } catch {
    return { ok: false, kind: "invalid_json", detail: "Request body must be valid UTF-8." };
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { ok: false, kind: "invalid_json", detail: "Request body must be valid JSON." };
  }

  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return { ok: false, kind: "invalid_json", detail: "Request body must be a JSON object." };
  }

  return { ok: true, data: parsed as Record<string, unknown> };
}

/** Return true if the honeypot field was populated or has an unexpected type. */
export function hasHoneypotValue(raw: Record<string, unknown>): boolean {
  if (!Object.prototype.hasOwnProperty.call(raw, "website_hp")) {
    return false;
  }
  const value = raw["website_hp"];
  if (value === undefined || value === "") {
    return false;
  }
  return true;
}

/** Extract the raw host portion of the URL authority before WHATWG IP canonicalization. */
function extractRawAuthorityHost(urlText: string): string | null {
  const schemeSep = urlText.indexOf("://");
  if (schemeSep === -1) {
    return null;
  }
  const afterScheme = urlText.slice(schemeSep + 3);
  const authorityEnd = afterScheme.search(/[/?#]/);
  const authority = authorityEnd === -1 ? afterScheme : afterScheme.slice(0, authorityEnd);
  if (!authority) {
    return null;
  }
  if (authority.includes("@")) {
    return "@";
  }
  if (authority.startsWith("[")) {
    return authority;
  }
  const colonIdx = authority.lastIndexOf(":");
  return colonIdx === -1 ? authority : authority.slice(0, colonIdx);
}

function hasForbiddenExecutableExtension(pathname: string): boolean {
  const candidates = new Set<string>([pathname]);
  let decoded = pathname;
  for (let pass = 0; pass < 2; pass += 1) {
    try {
      const next = decodeURIComponent(decoded);
      if (next === decoded) {
        break;
      }
      candidates.add(next);
      decoded = next;
    } catch {
      break;
    }
  }

  for (const candidate of candidates) {
    const normalized = candidate.toLowerCase().replace(/\/+$/, "");
    for (const ext of FORBIDDEN_EXECUTABLE_EXTENSIONS) {
      if (normalized.endsWith(ext)) {
        return true;
      }
    }
  }
  return false;
}

/**
 * Pure syntactic public URL validator (never performs outbound fetches or DNS lookups).
 * Rejects non-HTTP(S) schemes, credentials, IP literals, private/local suffixes,
 * and direct links to executable/installer binaries.
 */
export function validateSubmittedUrl(
  rawUrl: string,
): { ok: true; url: string } | { ok: false; reason: string } {
  const trimmed = rawUrl.trim();
  if (trimmed.length === 0) {
    return { ok: false, reason: "URL must not be empty." };
  }
  if (trimmed.length > MAX_URL_LENGTH) {
    return { ok: false, reason: `URL must be at most ${MAX_URL_LENGTH} characters.` };
  }
  if (ASCII_CTRL_OR_WS_RE.test(trimmed)) {
    return { ok: false, reason: "URL must not contain whitespace or control characters." };
  }

  const rawAuthorityHost = extractRawAuthorityHost(trimmed);
  if (rawAuthorityHost === "@") {
    return { ok: false, reason: "URLs with embedded credentials are not allowed." };
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return { ok: false, reason: "Must be a valid http:// or https:// URL." };
  }

  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return { ok: false, reason: "Only https:// and http:// URLs are allowed." };
  }

  if (parsed.username !== "" || parsed.password !== "") {
    return { ok: false, reason: "URLs with embedded credentials are not allowed." };
  }

  const rawHost = parsed.hostname.toLowerCase();
  if (rawHost.startsWith("[") || rawHost.includes(":")) {
    return { ok: false, reason: "IP address URLs are not allowed." };
  }

  const host = rawHost.replace(/\.+$/, "");
  if (!host || !host.includes(".")) {
    return { ok: false, reason: "URL must use a public domain name." };
  }

  if (
    host === "localhost" ||
    FORBIDDEN_HOST_SUFFIXES.some((suffix) => host.endsWith(suffix))
  ) {
    return { ok: false, reason: "Local or internal hostnames are not allowed." };
  }

  if (
    DOTTED_IPV4_RE.test(host) ||
    NUMERIC_OR_HEX_HOST_RE.test(host) ||
    (rawAuthorityHost !== null && NUMERIC_OR_HEX_HOST_RE.test(rawAuthorityHost))
  ) {
    return { ok: false, reason: "IP address URLs are not allowed." };
  }

  if (host.length > 253) {
    return { ok: false, reason: "URL hostname is too long." };
  }

  const labels = host.split(".");
  for (const label of labels) {
    if (!DNS_LABEL_RE.test(label)) {
      return { ok: false, reason: "URL contains an invalid domain name." };
    }
  }
  const tld = labels[labels.length - 1];
  if (!tld || tld.length < 2 || /^\d+$/.test(tld)) {
    return { ok: false, reason: "URL must use a valid public top-level domain." };
  }

  if (hasForbiddenExecutableExtension(parsed.pathname)) {
    return {
      ok: false,
      reason: "Direct links to executable or installer files are not allowed.",
    };
  }

  return { ok: true, url: trimmed };
}

/**
 * Sanitize untrusted user text for safe inclusion in a GitHub Issue parsed by
 * `.github/scripts/issue_parser.py`.
 *
 * - Strips Unicode BiDi overrides, BOM, and unsafe ASCII control chars.
 * - Strips raw HTML angle brackets (`<`, `>`).
 * - Neutralizes leading Markdown headings on every line (looped against peeling).
 * - Neutralizes `@mentions` and GitHub auto-closing keywords (`Closes #N`).
 */
export function sanitizeText(input: string, multiline: boolean): string {
  let text = input.replace(BIDI_AND_BOM_RE, "");

  if (multiline) {
    text = text.replace(/\r\n?/g, "\n").replace(/\t/g, " ").replace(MULTILINE_CTRL_RE, "");
  } else {
    text = text.replace(/[\r\n\t]+/g, " ").replace(SINGLELINE_CTRL_RE, "");
  }

  text = text.replace(/[<>]/g, "");

  const lines = text.split("\n").map((line) => {
    let cleaned = line;
    // WHY: Looping prevents peeled heading-spoofing payloads like "### ### Content Link".
    while (LEADING_HEADING_RE.test(cleaned)) {
      cleaned = cleaned.replace(LEADING_HEADING_RE, "");
    }
    cleaned = cleaned.replace(MENTION_RE, "$1[at]$2");
    cleaned = cleaned.replace(AUTOCLOSE_RE, "$1$2issue $3");
    return multiline ? cleaned.trimEnd() : cleaned.replace(/\s+/g, " ").trim();
  });

  if (multiline) {
    return lines.join("\n").trim();
  }
  return lines.join(" ").replace(/\s+/g, " ").trim();
}

function setFieldError(fields: Record<string, string>, key: string, message: string): void {
  Object.defineProperty(fields, key, {
    value: message,
    enumerable: true,
    configurable: true,
    writable: true,
  });
}

function validateTagArray<T extends string>(
  rawValue: unknown,
  allowed: ReadonlySet<string>,
  fieldName: string,
  fields: Record<string, string>,
): T[] {
  if (!Array.isArray(rawValue) || rawValue.length === 0) {
    setFieldError(fields, fieldName, "Select at least one allowed option.");
    return [];
  }

  const result: T[] = [];
  const seen = new Set<string>();
  for (const item of rawValue) {
    if (typeof item !== "string" || !allowed.has(item)) {
      setFieldError(fields, fieldName, "Contains an invalid or unsupported tag value.");
      return [];
    }
    if (!seen.has(item)) {
      seen.add(item);
      result.push(item as T);
    }
  }
  return result;
}

export type ValidationResult =
  | { ok: true; data: ValidatedSubmission }
  | { ok: false; fields: Record<string, string> };

/** Validate and sanitize an untrusted JSON object against SubmitResourceRequest. */
export function validateSubmissionPayload(raw: Record<string, unknown>): ValidationResult {
  // WHY: Null-prototype map avoids prototype mutation when reporting an unknown "__proto__" key.
  const fields = Object.create(null) as Record<string, string>;

  for (const key of Object.keys(raw)) {
    if (!ALLOWED_REQUEST_KEYS.has(key)) {
      setFieldError(fields, key, "Unknown field is not allowed.");
    }
  }

  // locale
  let locale: AllowedLocale = "en";
  if (typeof raw["locale"] !== "string") {
    setFieldError(fields, "locale", "Locale is required.");
  } else {
    const normalizedLocale = raw["locale"].trim().toLowerCase();
    if (!LOCALE_SET.has(normalizedLocale)) {
      setFieldError(fields, "locale", "Unsupported locale code.");
    } else {
      locale = normalizedLocale as AllowedLocale;
    }
  }

  // turnstileToken
  let turnstileToken = "";
  if (typeof raw["turnstileToken"] !== "string") {
    setFieldError(fields, "turnstileToken", "Verification token is required.");
  } else {
    const trimmedToken = raw["turnstileToken"].trim();
    if (
      trimmedToken.length === 0 ||
      trimmedToken.length > MAX_TURNSTILE_TOKEN_LENGTH ||
      ASCII_CTRL_OR_WS_RE.test(trimmedToken)
    ) {
      setFieldError(fields, "turnstileToken", "Verification token is invalid.");
    } else {
      turnstileToken = trimmedToken;
    }
  }

  // title (3..140 chars)
  let title = "";
  if (typeof raw["title"] !== "string") {
    setFieldError(fields, "title", "Title is required.");
  } else {
    title = sanitizeText(raw["title"], false);
    if (title.length < 3 || title.length > 140) {
      setFieldError(fields, "title", "Title must be between 3 and 140 characters.");
    }
  }

  // description (10..500 chars)
  let description = "";
  if (typeof raw["description"] !== "string") {
    setFieldError(fields, "description", "Description is required.");
  } else {
    description = sanitizeText(raw["description"], true);
    if (description.length < 10 || description.length > 500) {
      setFieldError(
        fields,
        "description",
        "Description must be between 10 and 500 characters.",
      );
    }
  }

  // original_link (required public URL)
  let originalLink = "";
  if (typeof raw["original_link"] !== "string") {
    setFieldError(fields, "original_link", "Content link is required.");
  } else {
    const urlCheck = validateSubmittedUrl(raw["original_link"]);
    if (!urlCheck.ok) {
      setFieldError(fields, "original_link", urlCheck.reason);
    } else {
      originalLink = urlCheck.url;
    }
  }

  // author_name (1..100 chars)
  let authorName = "";
  if (typeof raw["author_name"] !== "string") {
    setFieldError(fields, "author_name", "Author name is required.");
  } else {
    authorName = sanitizeText(raw["author_name"], false);
    if (authorName.length < 1 || authorName.length > 100) {
      setFieldError(fields, "author_name", "Author name must be between 1 and 100 characters.");
    }
  }

  // author_link (optional public URL)
  let authorLink: string | undefined;
  if (raw["author_link"] !== undefined && raw["author_link"] !== "") {
    if (typeof raw["author_link"] !== "string") {
      setFieldError(fields, "author_link", "Author link must be a string URL.");
    } else {
      const urlCheck = validateSubmittedUrl(raw["author_link"]);
      if (!urlCheck.ok) {
        setFieldError(fields, "author_link", urlCheck.reason);
      } else {
        authorLink = urlCheck.url;
      }
    }
  }

  // extra_button_1_label & extra_button_1_link (optional pair)
  let extraButton1Label: string | undefined;
  let extraButton1Link: string | undefined;
  const hasRawBtnLabel =
    raw["extra_button_1_label"] !== undefined && raw["extra_button_1_label"] !== "";
  const hasRawBtnLink =
    raw["extra_button_1_link"] !== undefined && raw["extra_button_1_link"] !== "";

  if (hasRawBtnLabel) {
    if (typeof raw["extra_button_1_label"] !== "string") {
      setFieldError(fields, "extra_button_1_label", "Extra button label must be a string.");
    } else {
      const sanitizedLabel = sanitizeText(raw["extra_button_1_label"], false);
      if (sanitizedLabel.length < 1 || sanitizedLabel.length > 60) {
        setFieldError(
          fields,
          "extra_button_1_label",
          "Extra button label must be between 1 and 60 characters.",
        );
      } else {
        extraButton1Label = sanitizedLabel;
      }
    }
  }

  if (hasRawBtnLink) {
    if (typeof raw["extra_button_1_link"] !== "string") {
      setFieldError(fields, "extra_button_1_link", "Extra button link must be a string URL.");
    } else {
      const urlCheck = validateSubmittedUrl(raw["extra_button_1_link"]);
      if (!urlCheck.ok) {
        setFieldError(fields, "extra_button_1_link", urlCheck.reason);
      } else {
        extraButton1Link = urlCheck.url;
      }
    }
  }

  if (hasRawBtnLink && !hasRawBtnLabel) {
    setFieldError(
      fields,
      "extra_button_1_label",
      "Extra button label is required when an extra button link is provided.",
    );
  }
  if (hasRawBtnLabel && !hasRawBtnLink) {
    setFieldError(
      fields,
      "extra_button_1_link",
      "Extra button link is required when an extra button label is provided.",
    );
  }

  // official (strict boolean)
  let official = false;
  if (typeof raw["official"] !== "boolean") {
    setFieldError(fields, "official", "Official flag must be a boolean.");
  } else {
    official = raw["official"];
  }

  // required tag arrays
  const machineModel = validateTagArray<AllowedMachineModel>(
    raw["machine_model"],
    MACHINE_MODEL_SET,
    "machine_model",
    fields,
  );
  const machineToolType = validateTagArray<AllowedMachineToolType>(
    raw["machine_tool_type"],
    TOOL_TYPE_SET,
    "machine_tool_type",
    fields,
  );
  const category = validateTagArray<AllowedCategory>(
    raw["category"],
    CATEGORY_SET,
    "category",
    fields,
  );
  const language = validateTagArray<AllowedLanguage>(
    raw["language"],
    LANGUAGE_SET,
    "language",
    fields,
  );

  // optional difficulty
  let difficulty: AllowedDifficulty | undefined;
  if (raw["difficulty"] !== undefined && raw["difficulty"] !== "") {
    if (typeof raw["difficulty"] !== "string" || !DIFFICULTY_SET.has(raw["difficulty"])) {
      setFieldError(fields, "difficulty", "Invalid difficulty level.");
    } else {
      difficulty = raw["difficulty"] as AllowedDifficulty;
    }
  }

  // optional cost
  let cost: AllowedCost | undefined;
  if (raw["cost"] !== undefined && raw["cost"] !== "") {
    if (typeof raw["cost"] !== "string" || !COST_SET.has(raw["cost"])) {
      setFieldError(fields, "cost", "Invalid cost option.");
    } else {
      cost = raw["cost"] as AllowedCost;
    }
  }

  // optional free_tags (0..10 tags, each 1..40 chars, no commas)
  const freeTags: string[] = [];
  if (raw["free_tags"] !== undefined) {
    if (!Array.isArray(raw["free_tags"])) {
      setFieldError(fields, "free_tags", "Free tags must be an array of strings.");
    } else if (raw["free_tags"].length > 10) {
      setFieldError(fields, "free_tags", "At most 10 free tags are allowed.");
    } else {
      const seenTags = new Set<string>();
      for (const rawTag of raw["free_tags"]) {
        if (typeof rawTag !== "string") {
          setFieldError(fields, "free_tags", "Each free tag must be a string.");
          break;
        }
        if (rawTag.includes(",")) {
          setFieldError(fields, "free_tags", "Individual free tags must not contain commas.");
          break;
        }
        const cleanedTag = sanitizeText(rawTag, false);
        if (cleanedTag.length < 1 || cleanedTag.length > 40) {
          setFieldError(fields, "free_tags", "Each free tag must be between 1 and 40 characters.");
          break;
        }
        const dedupeKey = cleanedTag.toLowerCase();
        if (!seenTags.has(dedupeKey)) {
          seenTags.add(dedupeKey);
          freeTags.push(cleanedTag);
        }
      }
    }
  }

  if (Object.keys(fields).length > 0) {
    return { ok: false, fields };
  }

  const data: ValidatedSubmission = {
    locale,
    turnstileToken,
    title,
    description,
    original_link: originalLink,
    author_name: authorName,
    official,
    machine_model: machineModel,
    machine_tool_type: machineToolType,
    category,
    language,
    free_tags: freeTags,
  };

  if (authorLink !== undefined) {
    data.author_link = authorLink;
  }
  if (extraButton1Label !== undefined && extraButton1Link !== undefined) {
    data.extra_button_1_label = extraButton1Label;
    data.extra_button_1_link = extraButton1Link;
  }
  if (difficulty !== undefined) {
    data.difficulty = difficulty;
  }
  if (cost !== undefined) {
    data.cost = cost;
  }

  return { ok: true, data };
}
