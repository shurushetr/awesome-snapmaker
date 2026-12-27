import type { ProblemDetails } from "./types";

const BASE_SECURITY_HEADERS: Readonly<Record<string, string>> = {
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "no-referrer",
  Vary: "Origin",
};

const PROBLEM_TYPE_BASE = "https://awesome-sm-list.xyz/problems";

export interface ProblemOptions {
  slug: string;
  fields?: Record<string, string>;
  headers?: Record<string, string>;
}

/** Emit an RFC 9457 application/problem+json response with zero internal leakage. */
export function problemResponse(
  status: number,
  title: string,
  detail: string,
  options: ProblemOptions,
): Response {
  const body: ProblemDetails = {
    type: `${PROBLEM_TYPE_BASE}/${options.slug}`,
    title,
    status,
    detail,
  };

  if (options.fields && Object.keys(options.fields).length > 0) {
    body.fields = options.fields;
  }

  return new Response(JSON.stringify(body), {
    status,
    headers: {
      ...BASE_SECURITY_HEADERS,
      ...(options.headers ?? {}),
      "Content-Type": "application/problem+json; charset=utf-8",
    },
  });
}

/** Emit a JSON response with defensive no-store security headers. */
export function jsonResponse(
  status: number,
  payload: unknown,
  extraHeaders?: Record<string, string>,
): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      ...BASE_SECURITY_HEADERS,
      ...(extraHeaders ?? {}),
      "Content-Type": "application/json; charset=utf-8",
    },
  });
}
