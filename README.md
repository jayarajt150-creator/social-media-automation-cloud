# Social Media Automation Cloud

Cloud-based AI content generation, visual rendering, Cloudinary hosting, scheduled publishing for LinkedIn and Instagram, and a live static SocialOps monitoring dashboard using GitHub Actions, Gemini, and Zapier MCP.

## Scheduling & Workflows

- **Social publishing** (`.github/workflows/generate-content.yml`): Triggered on **Sunday, Tuesday, and Thursday at 5:00 PM IST** via an external scheduler (`cron-job.org`) calling the GitHub `workflow_dispatch` REST API (avoiding GitHub Actions cron jitter).
  - Endpoint: `POST https://api.github.com/repos/jayarajt150-creator/social-media-automation-cloud/actions/workflows/generate-content.yml/dispatches`
  - Payload: `{"ref":"main","inputs":{"dry_run":false,"upload_to_cloudinary":true,"publish_to_social":true,"content_mode":"meme","approval_mode":"none"}}`
  - Auth security: Use a **fine-grained PAT** scoped exclusively to this repository with **Actions: Read and write** (and nothing else), and rotate it on a regular expiry schedule.
- **Daily status summary** (`.github/workflows/publishing-summary.yml`): Runs daily at 9:00 PM IST (`30 15 * * *` UTC fallback, or trigger via `cron-job.org` `workflow_dispatch` for exact timing). Verifies submitted permalinks and posts a summary to GitHub Step Summary + optional webhook.
- **Automated unit tests** (`.github/workflows/content-generation-tests.yml`): Runs on pull requests, pushes to `main`, and `workflow_dispatch`.
- **SocialOps Dashboard** (`.github/workflows/deploy-dashboard.yml`): Builds and deploys the static Next.js monitor (`dashboard/`) to GitHub Pages (`https://jayarajt150-creator.github.io/social-media-automation-cloud/`).

## How the pipeline works

1. **Modular generation & grounded topic selection (`scripts/generate_content.py` + `scripts/social_ops/`):**
   - Controlled by `CONTENT_MODE` (`meme`, `news`, or `auto`; configurable via `workflow_dispatch` input or repository variable `vars.CONTENT_MODE`).
   - Calls Gemini with Google Search grounding enabled and RSS trend signals, enforcing **specific article URLs** (rejecting bare homepages like `https://reuters.com` or generic `/news` landing pages) and checking URL reachability before generating copy.
   - Uses separate, non-contradictory prompt instructions for `AI MEMES` vs. news pillars and deduplicates against both `content_history.json` and `publishing_ledger.json`.
2. **Copy, licensing-safe imagery & deterministic typography (`scripts/social_ops/media.py` + `renderer.py`):**
   - Generates LinkedIn post copy (with a poster `highlight`) and a 4-slide Instagram carousel.
   - Sources cover visuals from curated stock APIs (`UNSPLASH_ACCESS_KEY`, `PIXABAY_API_KEY`, `PEXELS_API_KEY`), explicit `GEMINI_IMAGE_MODEL` generation (prioritized ahead of keyless stock), or commercial- and modification-safe Openverse / Wikimedia Commons photos.
   - Renders `1080x1350` PNGs using bundled open-source `.ttf` fonts (`assets/fonts/BarlowCondensed-Bold.ttf`, `IBMPlexSans-Regular.ttf`, `IBMPlexSans-Bold.ttf`) with category pill badges, Slide 1 lead text, footer tags, and `POSTER_BRAND_TEXT` branding.
3. **Image hosting & retention (`scripts/upload_to_cloudinary.py`):**
   - Validates PNG dimensions (`1080x1350`), uploads carousel slides (and LinkedIn poster unless `LINKEDIN_POST_MODE=text_only`) with `social-media-automation` tags, rolls back partial uploads automatically, and prunes assets older than `CLOUDINARY_RETENTION_DAYS` (default `90`).
4. **Optional human approval gate (`approval_mode`):**
   - Set `approval_mode: request_approval` to generate, upload previews to Cloudinary, store `pending_approval.json` on `publishing-state`, and deliver a webhook preview without posting.
   - Run again with `approval_mode: approve_pending` to publish the held package directly.
5. **Idempotent publishing & `publishing-state` branch isolation (`scripts/publish_content.py` + `scripts/publishing_ledger.py`):**
   - Validates all required connection secrets (including verifying `INSTAGRAM_PAGE_ID` is numeric) before making any external call.
   - Persists durable state (`publishing_ledger.json`, `content_history.json`, and `post_archive.json` for dashboard previews) on the isolated **`publishing-state`** branch (`[skip ci]`), keeping `main` clean for code commits and preventing rebase conflicts.
   - Classifies deterministic pre-creation errors (e.g., LinkedIn Step 1/2 upload failures or invalid page ID rejections) as `failed` (safe to retry) while keeping ambiguous post-write errors as `unknown` to prevent duplicates.

## Duplicate-publishing protection & CLI resolution

Before each LinkedIn or Instagram write request, the publisher computes a per-platform SHA-256 content fingerprint, claims the platform as `in_progress`, commits the checkpoint to `publishing-state`, and only then invokes Zapier MCP.

### Ledger statuses

- `pending`: No attempt has been made.
- `in_progress`: Claim saved before the external request. Blocks automatic retries.
- `submitted`: Zapier returned a post ID or permalink without an error. Blocks duplicates.
- `succeeded`: Post was verified live on the platform.
- `unknown`: Ambiguous outcome after request dispatch. Blocks automatic retries.
- `failed`: Confirmed not created (pre-publish failure or operator verified); allows retry.

### Resolving an `unknown` or `in_progress` attempt via CLI

```bash
python scripts/publishing_ledger.py --list-unresolved
python scripts/publishing_ledger.py --resolve <fingerprint-prefix> --platform linkedin --status failed --note "Confirmed no post created"
python scripts/publishing_ledger.py --resolve <fingerprint-prefix> --platform instagram --status succeeded --external-id 18054718085820361
```

## Required Setup & GitHub Secrets

Configure under **Settings → Secrets and variables → Actions → Repository secrets**:

### Core Secrets
- `GEMINI_API_KEY`: Google Gemini API key from Google AI Studio.
- `GEMINI_MODEL`: Primary Gemini model (e.g., `gemini-2.5-flash`).
- `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`: Cloudinary credentials.
- `ZAPIER_MCP_TOKEN`: Zapier MCP Bearer Token.

### Social Connection Secrets
- `LINKEDIN_CONNECTION_ID`: LinkedIn Zapier Connection UUID.
- `INSTAGRAM_CONNECTION_ID`: Instagram Business Zapier Connection UUID.
- `INSTAGRAM_PAGE_ID`: **Numeric** Instagram Business Page ID (e.g., `178414...`, not a UUID).

### Optional Secrets & Repository Variables
- Secret `GEMINI_IMAGE_MODEL`: Gemini / Imagen model for editorial cover image generation.
- Secret `UNSPLASH_ACCESS_KEY`, `PIXABAY_API_KEY`, `PEXELS_API_KEY`: Curated stock photography API keys.
- Secret `PUBLISHING_ALERT_WEBHOOK_URL`: HTTPS webhook URL for Slack, Discord, or Zapier Catch Hook alerts and approval previews.
- Variable `CONTENT_MODE`: Default content pillar mode (`meme`, `news`, or `auto`).
- Variable `GEMINI_FALLBACK_MODELS`: Comma-separated fallback Gemini text models.
- Variable `POSTER_BRAND_TEXT`: Bottom-right branding text on the LinkedIn poster (defaults to `JAYARAJ T | PERSPECTIVE`; set to `none` to hide).
- Variable `LINKEDIN_POST_MODE`: `native_image` (default), `text_only`, or `image_card`.
- Variable `CLOUDINARY_RETENTION_DAYS`: Days to retain tagged Cloudinary assets before auto-pruning (defaults to `90`; set `0` to disable).

## Running tests locally

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -p "test_*.py" -v
python scripts/generate_content.py --dry-run
```
