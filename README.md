# Social Media Automation Cloud

Cloud-based AI content generation, visual rendering, Cloudinary hosting, and scheduled publishing for LinkedIn and Instagram using GitHub Actions, Gemini, and Zapier MCP.

## Scheduled workflows

- **Social publishing** (`.github/workflows/generate-content.yml`): Sunday, Tuesday, and Thursday at 5:00 PM India Standard Time (`30 11 * * 0,2,4` UTC).
- **Daily status summary** (`.github/workflows/publishing-summary.yml`): Daily at 9:00 PM India Standard Time (`30 15 * * *` UTC).
- **Automated unit tests** (`.github/workflows/content-generation-tests.yml`): Runs on pull requests and pushes to `main`.

## How the pipeline works

1. **Grounded topic selection (`scripts/generate_content.py`):**
   - Calls Gemini with Google Search grounding enabled (falling back cleanly if a configured model does not support search grounding) across the configured content pillars.
   - Deduplicates against both `data/publishing/content_history.json` and `data/publishing/publishing_ledger.json` so previously covered topics are not repeated.
2. **Copy & visual rendering (`scripts/generate_content.py`):**
   - Generates LinkedIn post copy (with a dedicated poster `highlight`) and a 4-slide Instagram carousel.
   - Optionally generates an AI editorial cover image via Gemini / Imagen (`GEMINI_IMAGE_MODEL`), falling back to a dark emerald editorial gradient.
   - Renders `1080x1350` PNGs for the LinkedIn poster and all four Instagram slides, saving generated artifacts to `data/publishing/` (uploaded as GitHub Actions workflow artifacts for 14 days, not committed to Git).
3. **Image hosting (`scripts/upload_to_cloudinary.py`):**
   - Validates PNG dimensions (`1080x1350`) and uploads the carousel slides and LinkedIn poster to Cloudinary with `social-media-automation` tags.
   - Rolls back partial uploads automatically if any file fails.
4. **Idempotent publishing (`scripts/publish_content.py` + `scripts/publishing_ledger.py`):**
   - Validates all required connection secrets (including verifying `INSTAGRAM_PAGE_ID` is numeric, not a Zapier connection UUID) before making any external call.
   - Uses `data/publishing/publishing_ledger.json` as a durable per-platform checkpoint committed to `main` before and after each Zapier MCP write request.
   - Commits updated `data/publishing/content_history.json` alongside the ledger so topic history persists across scheduled runs.

## Duplicate-publishing protection

Before each LinkedIn or Instagram write request, the publisher:

1. Computes a separate SHA-256 content fingerprint per platform (excluding generation timestamps and volatile Cloudinary URLs).
2. Claims that platform as `in_progress` in `data/publishing/publishing_ledger.json`.
3. Commits and pushes the ledger checkpoint to `main` (with automatic `git pull --rebase` retry).
4. Sends the Zapier MCP write request only after the GitHub checkpoint succeeds.
5. Inspects the returned payload for provider errors and requires a platform post ID or platform-owned permalink before marking the entry `submitted`; otherwise marks it `unknown`.

### Ledger statuses

- `pending`: No attempt has been made.
- `in_progress`: Claim saved before the external request. Blocks automatic retries.
- `submitted`: Zapier returned a post ID or permalink without an error. Blocks duplicates.
- `succeeded`: Post was independently verified on the platform.
- `unknown`: Request failed or outcome could not be confirmed. Blocks automatic retries.
- `failed`: Operator verified that no post was created; allows a deliberate retry.

### Resolving an `unknown` or `in_progress` attempt

Never reset `in_progress` or `unknown` automatically:

1. Check your LinkedIn or Instagram account, Zapier task history, and the GitHub Actions run log.
2. Open `data/publishing/publishing_ledger.json` on `main` and locate the entry by `source_topic` or `content_fingerprint`.
3. If the post exists, change the platform's `status` to `succeeded` (and fill in `external_id` if known).
4. Only if confirmed not created, change `status` to `failed` to allow a retry.
5. Commit the change to `main`.

## Required Setup & GitHub Secrets

Configure under **Settings → Secrets and variables → Actions → Repository secrets**:

### Core Secrets
- `GEMINI_API_KEY`: Google Gemini API key from Google AI Studio.
- `GEMINI_MODEL`: Primary Gemini model (e.g., `gemini-2.5-flash`).
- `CLOUDINARY_CLOUD_NAME`: Cloudinary cloud name.
- `CLOUDINARY_API_KEY`: Cloudinary API key.
- `CLOUDINARY_API_SECRET`: Cloudinary API secret.
- `ZAPIER_MCP_TOKEN`: Zapier MCP Bearer Token.

### Social Connection Secrets
- `LINKEDIN_CONNECTION_ID`: Your LinkedIn Zapier Connection UUID.
- `INSTAGRAM_CONNECTION_ID`: Your Instagram Business Zapier Connection UUID.
- `INSTAGRAM_PAGE_ID`: Your **numeric** Instagram Business Page ID (e.g., `178414...`, **not** the Zapier connection UUID).

> **Tip to find your IDs:**
> Run **Generate and Publish Social Content** via `workflow_dispatch` with `inspect_zapier_connections: true` and `inspect_instagram_page_options: true`, then copy the values from the Actions log.

### Optional Secrets & Repository Variables
- Secret `GEMINI_IMAGE_MODEL`: Override image generation model for Slide 1 / LinkedIn poster covers.
- Secret `PUBLISHING_ALERT_WEBHOOK_URL`: HTTPS webhook URL for Slack, Discord, or Zapier Catch Hook failure alerts and daily summaries.
- Variable `GEMINI_FALLBACK_MODELS`: Comma-separated fallback Gemini text models (e.g., `gemini-2.5-flash`).
- Variable `POSTER_BRAND_TEXT`: Bottom-right branding text on the LinkedIn poster (defaults to `JAYARAJ T | PERSPECTIVE`).
- Variable `LINKEDIN_POST_MODE`: `native_image` (default; uploads the poster natively as a real LinkedIn image post via Zapier custom action `linkedin_publish_native_image_post`, with no Cloudinary link card), `text_only`, or `image_card`.

## Running tests locally

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -p "test_*.py" -v
python scripts/generate_content.py --dry-run
```
