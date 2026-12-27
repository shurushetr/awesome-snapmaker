# Cloudflare Pages & Web Submission Deployment Guide

This repository deploys the static Awesome Snapmaker List directory and the same-origin `POST /api/submit` submission endpoint on **Cloudflare Pages** (zero runtime npm dependencies).

## Architecture Overview

- **Static Assets (`dist/`):** Generated at build time from `index.html`, `styles.css`, `app.js`, `_headers`, `data.yml`, `locales/*.yml`, and web images.
- **Same-Origin API (`functions/api/submit.ts`):** Cloudflare Pages Function handling `POST /api/submit`.
  - Validates same-origin `Origin` / `Sec-Fetch-Site`, `Content-Type: application/json`, `<= 8192`-byte payload cap, honeypot, strict request DTO keys, tag allow-lists synced from `data.yml`, syntactic public URLs (zero outbound fetches to submitted URLs), and Markdown/HTML/mention/auto-close sanitization.
  - Verifies **Cloudflare Turnstile** server-side (`success`, `hostname`, `action`).
  - Authenticates via a least-privilege **GitHub App** (`Issues: Read & Write` only) using Web Crypto RS256 JWT signing.
  - Enforces a fail-closed open-issue circuit breaker (`MAX_OPEN_WEB_ISSUES`, default `25` open `source:web` issues) before creating a GitHub Issue formatted identically to `.github/ISSUE_TEMPLATE/01-submit-resource-en.yml`.
  - Stores zero submitter PII (no IP address, User-Agent, or email is ever written to GitHub).

---

## 1. Create a Least-Privilege GitHub App

Create a dedicated GitHub App so the submission endpoint never holds a personal access token or code-write permissions.

1. Go to **GitHub Settings -> Developer settings -> GitHub Apps -> New GitHub App**.
2. Configure the app:
   - **GitHub App name:** e.g. `awesome-snapmaker-web-submit`
   - **Homepage URL:** `https://awesome-sm-list.xyz`
   - **Webhook:** Uncheck **Active** (webhooks are not required).
3. Under **Permissions -> Repository permissions**:
   - **Issues:** `Read and write`
   - Leave **all other permissions** (`Contents`, `Pull requests`, `Actions`, `Metadata` beyond default read, etc.) set to **No access**.
4. Under **Where can this GitHub App be installed?**: select **Only on this account**.
5. Click **Create GitHub App**, then note the **App ID** (`GITHUB_APP_ID`).
6. Scroll to **Private keys** and click **Generate a private key** to download the `.pem` file (`GITHUB_APP_PRIVATE_KEY`).
   - Both standard GitHub PKCS#1 (`-----BEGIN RSA PRIVATE KEY-----`) and PKCS#8 (`-----BEGIN PRIVATE KEY-----`) PEM files are supported natively by `functions/_lib/github-app.ts` with no manual conversion required.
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
   - **Secret Key** (private): store as `TURNSTILE_SECRET_KEY` in Cloudflare Pages Secrets (never commit it to Git).

---

## 3. Configure Cloudflare Pages Project

1. Open **Cloudflare Dashboard -> Workers & Pages -> Create -> Pages** and connect `shurushetr/awesome-snapmaker` (or deploy via Wrangler CI).
2. Build settings:
   - **Production branch:** `main`
   - **Build command:**
     ```bash
     pip install --require-hashes -r requirements.txt && python3 scripts/sync_submit_schema.py --check && python3 .github/scripts/build_site.py
     ```
   - **Build output directory:** `dist`
3. Attach the custom domain **`awesome-sm-list.xyz`** under **Pages Project -> Custom domains** (Cloudflare provisions TLS automatically for the proxied apex record).
4. Configure **Environment Variables** (non-secret values already default in `wrangler.toml`):

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `ALLOWED_ORIGIN` | `https://awesome-sm-list.xyz` | Exact allowed `Origin` header for `POST /api/submit` |
| `TURNSTILE_EXPECTED_HOSTNAME` | `awesome-sm-list.xyz` | Expected Turnstile `hostname` claim |
| `TURNSTILE_EXPECTED_ACTION` | `submit-resource` | Expected Turnstile `action` claim |
| `GITHUB_REPO` | `shurushetr/awesome-snapmaker` | Target `owner/repo` for created issues |
| `MAX_OPEN_WEB_ISSUES` | `25` | Fail-closed circuit breaker threshold (`1`–`100`) for open `source:web` issues |

5. Configure **Encrypted Secrets** under **Pages Project -> Settings -> Variables and Secrets** (or via `npx wrangler pages secret put <NAME> --project-name awesome-snapmaker`):

| Secret Name | Source |
| :--- | :--- |
| `TURNSTILE_SECRET_KEY` | Cloudflare Turnstile widget Secret Key |
| `GITHUB_APP_ID` | Numeric GitHub App ID |
| `GITHUB_APP_INSTALLATION_ID` | Numeric installation ID on `shurushetr/awesome-snapmaker` |
| `GITHUB_APP_PRIVATE_KEY` | Full PEM contents of the GitHub App private key |

6. Recommended **Cloudflare WAF Rate Limiting Rule** (Free plan):
   - **URI Path** equals `/api/submit` and **Request Method** equals `POST`
   - **Rate:** `5 requests per 10 minutes` per IP -> **Action:** `Block` (`429 Too Many Requests`).

---

## 4. Schema Sync & Local Verification

Whenever `data.yml` (`allowed_tags`) or `locales/*.yml` changes, regenerate the Pages Function allow-list schema and verify tests locally:

```bash
python3 scripts/sync_submit_schema.py
python3 scripts/sync_submit_schema.py --check
npm ci
npm run typecheck
npm test
```

### Post-Deploy Smoke Checks

```bash
# 1. Verify non-POST returns RFC 9457 405 + Allow: POST
curl -i https://awesome-sm-list.xyz/api/submit

# 2. Verify mismatched Origin returns RFC 9457 403
curl -i -X POST https://awesome-sm-list.xyz/api/submit \
  -H 'Origin: https://evil.example' \
  -H 'Content-Type: application/json' \
  -d '{}'
```
