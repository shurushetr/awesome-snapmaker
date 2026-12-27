import type {
  AllowedCategory,
  AllowedCost,
  AllowedDifficulty,
  AllowedLanguage,
  AllowedLocale,
  AllowedMachineModel,
  AllowedMachineToolType,
} from "./generated-schema";

/** Public JSON request contract for POST /api/submit (shared with frontend). */
export interface SubmitResourceRequest {
  locale: string;
  turnstileToken: string;
  website_hp?: string;
  title: string;
  description: string;
  original_link: string;
  author_name: string;
  author_link?: string;
  extra_button_1_label?: string;
  extra_button_1_link?: string;
  official: boolean;
  machine_model: string[];
  machine_tool_type: string[];
  category: string[];
  language: string[];
  difficulty?: string;
  cost?: string;
  free_tags?: string[];
}

/** Public JSON success response for HTTP 201 Created. */
export interface SubmitResourceResponse {
  issueUrl: string;
  issueNumber: number;
}

/** RFC 9457 Problem Details error payload (application/problem+json). */
export interface ProblemDetails {
  type: string;
  title: string;
  status: number;
  detail: string;
  fields?: Record<string, string>;
}

/** Cloudflare Worker runtime environment bindings. */
export interface Env {
  ALLOWED_ORIGIN?: string;
  TURNSTILE_SECRET_KEY?: string;
  TURNSTILE_EXPECTED_HOSTNAME?: string;
  TURNSTILE_EXPECTED_ACTION?: string;
  GITHUB_APP_ID?: string;
  GITHUB_APP_INSTALLATION_ID?: string;
  GITHUB_APP_PRIVATE_KEY?: string;
  GITHUB_REPO?: string;
  MAX_OPEN_WEB_ISSUES?: string;
  ASSETS?: Fetcher;
}

/** Strictly validated, sanitized submission ready for Turnstile and GitHub. */
export interface ValidatedSubmission {
  locale: AllowedLocale;
  turnstileToken: string;
  title: string;
  description: string;
  original_link: string;
  author_name: string;
  author_link?: string;
  extra_button_1_label?: string;
  extra_button_1_link?: string;
  official: boolean;
  machine_model: AllowedMachineModel[];
  machine_tool_type: AllowedMachineToolType[];
  category: AllowedCategory[];
  language: AllowedLanguage[];
  difficulty?: AllowedDifficulty;
  cost?: AllowedCost;
  free_tags: string[];
}
