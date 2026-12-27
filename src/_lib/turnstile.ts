const TURNSTILE_SITEVERIFY_URL =
  "https://challenges.cloudflare.com/turnstile/v0/siteverify";
const TURNSTILE_TIMEOUT_MS = 8000;

export interface TurnstileVerifyParams {
  secretKey: string;
  token: string;
  expectedHostname: string;
  expectedAction: string;
  remoteIp?: string | null;
  fetchImpl?: typeof fetch;
}

export type TurnstileVerifyResult =
  | { ok: true }
  | { ok: false; status: 403 | 502; detail: string };

interface TurnstileSiteverifyPayload {
  success?: unknown;
  hostname?: unknown;
  action?: unknown;
}

/**
 * Verify a Cloudflare Turnstile token server-side (fail-closed).
 * Enforces success === true, expected hostname, and expected action.
 */
export async function verifyTurnstileToken(
  params: TurnstileVerifyParams,
): Promise<TurnstileVerifyResult> {
  const fetchFn = params.fetchImpl ?? fetch;
  const formBody = new URLSearchParams();
  formBody.set("secret", params.secretKey);
  formBody.set("response", params.token);
  if (params.remoteIp && params.remoteIp.trim().length > 0) {
    formBody.set("remoteip", params.remoteIp.trim());
  }

  let response: Response;
  try {
    response = await fetchFn(TURNSTILE_SITEVERIFY_URL, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body: formBody.toString(),
      signal: AbortSignal.timeout(TURNSTILE_TIMEOUT_MS),
    });
  } catch {
    return {
      ok: false,
      status: 502,
      detail: "Verification service is temporarily unavailable.",
    };
  }

  if (!response.ok) {
    return {
      ok: false,
      status: 502,
      detail: "Verification service returned an unexpected error.",
    };
  }

  let payload: TurnstileSiteverifyPayload;
  try {
    const parsed: unknown = await response.json();
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      return {
        ok: false,
        status: 502,
        detail: "Verification service returned an invalid response.",
      };
    }
    payload = parsed as TurnstileSiteverifyPayload;
  } catch {
    return {
      ok: false,
      status: 502,
      detail: "Verification service returned an unreadable response.",
    };
  }

  if (payload.success !== true) {
    return {
      ok: false,
      status: 403,
      detail: "Human verification failed. Please complete the challenge and retry.",
    };
  }

  const receivedHostname =
    typeof payload.hostname === "string" ? payload.hostname.trim().toLowerCase() : "";
  if (receivedHostname !== params.expectedHostname.trim().toLowerCase()) {
    return {
      ok: false,
      status: 403,
      detail: "Human verification failed hostname validation.",
    };
  }

  const receivedAction = typeof payload.action === "string" ? payload.action.trim() : "";
  if (receivedAction !== params.expectedAction.trim()) {
    return {
      ok: false,
      status: 403,
      detail: "Human verification failed action validation.",
    };
  }

  return { ok: true };
}
