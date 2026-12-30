# Cloudflare Workers with Static Assets Deployment Guide

This repository deploys the static Awesome Snapmaker List directory and the same-origin `POST /api/submit` API using **Cloudflare Workers with Static Assets** (`wrangler.toml`, zero runtime npm dependencies).

## Architecture Overview

- **Static Assets (`dist/`):** Built from `index.html`, `404.html`, `styles.css`, zero-bundler native ESM `js/*.js`, `robots.txt`, `favicon.svg`, `favicon.ico`, `_headers`, minified `data.json` (with build-time sanitized `description_html`) + backwards-compatible `data.yml`, minified `locales/*.json` + `locales/*.yml`, `sitemap.xml`, localized `/<lang>/` shells, per-record static landing pages under `/r/<id>/`, and web images. Served directly from Cloudflare's asset CDN (`dist/_headers` applies automatically; `not_found_handling = "404-page"` serves `404.html` for missing non-API paths) at zero Worker invocations.
- **Same-Origin API (`src/index.ts`):** Triggered only on `/api/*` via `run_worker_first = ["/api/*"]` in `wrangler.toml`:
  - `POST /api/submit`: validates exact `Origin` and `Sec-Fetch-Site`, `Content-Type: application/json`, `<= 8192`-byte streamed payload cap, honeypot, strict allow-listed DTO keys (BOPLA defense), tags synced from `data.yml`, syntactic public URLs (zero outbound fetches to submitted URLs), and Markdown/HTML/BiDi/`@mention`/auto-close sanitization.
  - Verifies **Cloudflare Turnstile** server-side (`success`, `hostname`, `action`).
  - Authenticates via a least-privilege **GitHub App** (`Issues: Read & Write` only) using Web Crypto RS256 JWT signing (supports both PKCS#1 and PKCS#8 PEM keys natively).
  - Enforces a fail-closed open-issue circuit breaker (`MAX_OPEN_WEB_ISSUES`, default `25` open `source:web` issues) before creating a GitHub Issue formatted identically to `.github/ISSUE_TEMPLATE/01-submit-resource-en.yml`.
  - Stores zero submitter PII (no IP address, User-Agent, or email is ever written to GitHub).
  - Non-POST requests to `/api/submit` return RFC 9457 `405 Method Not Allowed` with `Allow: POST`; any other `/api/*` route returns RFC 9457 `404 Not Found`.

---

## 1. Create a Least-Privilege GitHub App

Create a dedicated GitHub App so the Worker never holds a personal access token or code-write permissions.

1. Go to **GitHub Settings -> Developer settings -> GitHub Apps -> New GitHub App**.
2. Configure the app:
   - **GitHub App name:** e.g. `awesome-snapmaker-web-submit`
   - **Homepage URL:** `https://awesome-sm-list.xyz`
   - **Webhook:** Uncheck **Active** (webhooks are not required).
3. Under **Permissions -> Repository permissions**:
   - **Issues:** `Read and write`
   - Leave **all other permissions** (`Contents`, `Pull requests`, `Actions`, etc.) set to **No access**.
4. Under **Where can this GitHub App be installed?**: select **Only on this account**.
5. Click **Create GitHub App**, then copy the **App ID** (`GITHUB_APP_ID`).
6. Scroll to **Private keys** and click **Generate a private key** to download the `.pem` file (`GITHUB_APP_PRIVATE_KEY`).
   - Both standard GitHub PKCS#1 (`-----BEGIN RSA PRIVATE KEY-----`) and PKCS#8 (`-----BEGIN PRIVATE KEY-----`) PEM files are supported natively by `src/_lib/github-app.ts` with no manual conversion required.
7. Go to **Install App** and install it on **Only select repositories -> `shurushetr/awesome-snapmaker`**.
8. Copy the numeric **Installation ID** from the installation settings URL (`https://github.com/settings/installations/<INSTALLATION_ID>`) for `GITHUB_APP_INSTALLATION_ID`.

### Required Repository Labels

Ensure these lowercase labels exist on `shurushetr/awesome-snapmaker` before enabling web submissions:

- `new-submission`
- `pending-content-review`
- `approved`
- `duplicate`
- `rejected`
- `source:web`
- One `lang:<locale>` label per file in `locales/*.yml` (e.g., `lang:en`, `lang:de`, `lang:zh-cn`, `lang:zh-hk`, `lang:en-pirate`).

---

## 2. Create a Cloudflare Turnstile Widget

1. Open the **Cloudflare Dashboard -> Turnstile -> Add widget**.
2. Configure the widget:
   - **Widget name:** `awesome-sm-list.xyz-submit`
   - **Hostnames:** `awesome-sm-list.xyz`
   - **Widget Mode:** `Managed`
3. Copy:
   - **Site Key** (public): set in `<meta name="turnstile-sitekey" content="<SITE_KEY>">` in `index.html`.
   - **Secret Key** (private): store as `TURNSTILE_SECRET_KEY` in the Worker's runtime Secrets (never commit it to Git).

---

## 3. Deploy via Cloudflare Workers Builds (`+ Create application`)

1. Open **Cloudflare Dashboard -> Compute & AI -> Workers & Pages -> `+ Create application`**.
2. Select **Continue with GitHub** and choose `shurushetr/awesome-snapmaker`.
3. Configure the build and deploy commands:
   - **Project / Worker name:** `awesome-snapmaker` (matches `name` in `wrangler.toml`)
   - **Production branch:** `main`
   - **Build command:** *(Cloudflare Workers Builds auto-runs `pip install -r requirements.txt` before this command)*
     ```bash
     python3 scripts/sync_submit_schema.py --check && python3 .github/scripts/build_site.py
     ```
   - **Deploy command:**
     ```bash
     npx wrangler deploy
     ```
   - **Enable Preview builds (`Settings -> Builds -> Previews Base -> Builds for Preview branches`):** Recommend toggling **Off** — GitHub Actions (`[CI] Validate Repository`) already smoke-builds `./dist` and runs the full Python/TypeScript test suites on every PR, avoiding redundant Cloudflare builds and bot comments on automated submission or Dependabot PRs. *(If you choose to enable Preview builds, note that `Settings -> Builds` stores separate `Production` and `Previews Base` build commands, and `Previews Base` defaults to `npx wrangler preview`.)*
4. **Advanced settings -> Build variables:** Leave **empty** during initial creation (the build step only compiles static assets and checks schema parity; runtime secrets are never needed at build time).
5. Click **Create and deploy** to complete the initial build and Worker creation.

### Configure Runtime Variables and Secrets (Post-Deploy)

After the initial deploy succeeds, open the Worker's **Settings -> Variables and secrets** (under **Production**) and add the 2 required encrypted secrets (or push them via `npx wrangler secret put <NAME>`). `GITHUB_APP_ID` and `GITHUB_APP_INSTALLATION_ID` can stay in `wrangler.toml` `[vars]` or be overridden as plaintext Variables in the Dashboard:

| Name | Type | Value |
| :--- | :--- | :--- |
| `GITHUB_APP_ID` | Variable (in `wrangler.toml` `[vars]`) | Numeric GitHub App ID |
| `GITHUB_APP_INSTALLATION_ID` | Variable (in `wrangler.toml` `[vars]`) | Numeric installation ID on `shurushetr/awesome-snapmaker` |
| `GITHUB_APP_PRIVATE_KEY` | **Secret** (Encrypted) | Full PEM contents of the GitHub App private key |
| `TURNSTILE_SECRET_KEY` | **Secret** (Encrypted) | Cloudflare Turnstile widget Secret Key |

The remaining non-secret configuration variables already have safe production defaults in `wrangler.toml` `[vars]` (and in `src/index.ts`), and `keep_vars = true` preserves Dashboard plaintext variables across future Git deploys:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `ALLOWED_ORIGIN` | `https://awesome-sm-list.xyz` | Exact allowed `Origin` header for `POST /api/submit` |
| `TURNSTILE_EXPECTED_HOSTNAME` | `awesome-sm-list.xyz` | Expected Turnstile `hostname` claim |
| `TURNSTILE_EXPECTED_ACTION` | `submit-resource` | Expected Turnstile `action` claim |
| `GITHUB_REPO` | `shurushetr/awesome-snapmaker` | Target `owner/repo` for created issues |
| `MAX_OPEN_WEB_ISSUES` | `25` | Fail-closed circuit breaker threshold (`1`–`100`) for open `source:web` issues |

### Connect Custom Domain & Rate Limiting

1. Open the Worker's **Domains** tab -> add Custom Domain **`awesome-sm-list.xyz`**. Cloudflare automatically provisions TLS and routes the apex domain to the Worker and its static assets.
   - Keep `awesome-snapmaker.xyz` configured as a `301` redirect to `https://awesome-sm-list.xyz/` (no separate Worker route needed).
2. Add a **Cloudflare WAF Rate Limiting Rule** on the `awesome-sm-list.xyz` zone:
   - **Expression:** `URI Path` equals `/api/submit`
   - **Free plan rate:** `5 requests per 10 seconds` per IP (`10s` mitigation timeout, the Free-plan maximum) -> **Action:** `Block` (`429 Too Many Requests`). *(Higher plans can widen the window, e.g., `5 requests per 10 minutes`.)*

---

## 4. Schema Sync & Local Verification

Whenever `data.yml` (`allowed_tags`) or `locales/*.yml` changes, regenerate the Worker allow-list schema and verify tests locally:

```bash
python3 scripts/sync_submit_schema.py
python3 scripts/sync_submit_schema.py --check
npm ci
npm run typecheck
npm test
```

### Post-Deploy Smoke Checks

```bash
# 1. Verify non-POST on /api/submit returns RFC 9457 405 + Allow: POST
curl -i https://awesome-sm-list.xyz/api/submit

# 2. Verify unknown /api/* path returns RFC 9457 404
curl -i https://awesome-sm-list.xyz/api/unknown

# 3. Verify mismatched Origin returns RFC 9457 403
curl -i -X POST https://awesome-sm-list.xyz/api/submit \
  -H 'Origin: https://evil.example' \
  -H 'Content-Type: application/json' \
  -d '{}'
```
