# Social Media Automation Cloud

Cloud-based content research, generation, and scheduled publishing for LinkedIn and Instagram.

## Scheduled workflows

- Daily trend research: 9:00 AM India Standard Time.
- Social publishing: Sunday, Tuesday, and Thursday at 5:00 PM India Standard Time.
- Research reports: `data/reports.md`.
- Latest research cache: `data/research.json`.

## Research freshness protection

The content generator refuses to use research unless all of the following are true:

- `status` is `complete`.
- The `generated_at` timestamp is valid ISO-8601 and includes a timezone.
- The research is no more than 24 hours old.
- The timestamp is not more than 10 minutes in the future.
- At least one titled topic and at least one source record are present.
- `candidate_count` is a positive integer.

The check runs inside `scripts/generate_content.py`, so it protects both scheduled and manually dispatched generation/publishing runs. A stale, partial, malformed, or empty cache stops the workflow before Cloudinary upload or any social publishing action.

The research job no longer writes a `collected_pending_analysis` result over `data/research.json`. It validates Gemini's topics before touching successful outputs, stages the report, history, and cache, and replaces `data/research.json` last. The GitHub workflow commits research files only when the research script succeeds. Therefore a failed source collection, Gemini request, empty response, invalid history file, or failed staging step leaves the last committed successful research cache available.

## Research source coverage and source URL validation

Each research lane now combines its existing community/search discovery sources (Reddit, Google News, and Hacker News) with relevant authoritative feeds:

- Google Search Central Blog and official documentation updates for SEO and Search changes.
- Meta for Business News for Meta advertising and social platform updates.
- LinkedIn for Marketing Blog for B2B marketing, LinkedIn features, and platform guidance.
- HubSpot Marketing Blog for marketing strategy, SEO, AI, automation, and business growth.

Official feeds are assigned to relevant content lanes rather than blindly copied into every lane. RSS/Atom entries with a parseable publication date older than 30 days are skipped; entries without a usable date remain eligible and are not assigned a `published_at` value.

Gemini is told to copy source URLs exactly from collected candidates. Before any report, history, or cache files are replaced, Python now verifies that every selected topic has at least one source URL, that each URL is a valid absolute HTTP(S) URL, and that each URL exactly matches one of the URLs supplied in the candidate list. Missing, malformed, invented, altered, or external-to-the-candidate-list URLs fail the research run, preserving the last successful cache.

## Duplicate-publishing protection

The publishing workflow uses `data/publishing/publishing_ledger.json` as a durable per-platform record.

Before each LinkedIn or Instagram write request, the publisher:

1. Creates a separate content fingerprint for each platform: LinkedIn post text for LinkedIn, and Instagram caption, hashtags, and six slide texts for Instagram.
2. Claims that platform as `in_progress`.
3. Saves the ledger and commits it to `main`.
4. Sends the Zapier publishing request only after the GitHub checkpoint succeeds.
5. Saves and commits the resulting state before moving to the next platform.

The fingerprint deliberately excludes generation timestamps and Cloudinary asset URLs. Re-generating the same post and uploading the same carousel again therefore does not create a new fingerprint solely because the upload URLs changed.

The workflow requires `contents: write` permission and runs publishing only from `main`. If the ledger cannot be committed to `main`, the publisher stops before sending that platform's external write request.

### Ledger statuses

- `pending`: no attempt has been made.
- `in_progress`: a claim was saved before the external request. A runner interruption may have happened before or after the request, so this status blocks retries.
- `submitted`: Zapier returned without an MCP error. This blocks duplicates, but is not independent proof that the post is visible on the social platform.
- `succeeded`: the post was independently verified.
- `unknown`: the request returned an error or its outcome could not be determined. This blocks retries.
- `failed`: an operator verified that the post was not created. This status allows a deliberate retry.

Only `pending` and `failed` states can be claimed for another attempt. LinkedIn and Instagram are tracked independently.

### Resolving an uncertain attempt

Never reset `in_progress` or `unknown` automatically.

1. Open the relevant LinkedIn or Instagram account and check whether the post exists. Also inspect the Zapier task history and the GitHub Actions log for that run.
2. Open `data/publishing/publishing_ledger.json` on the `main` branch and find the entry using its `source_topic` or `content_fingerprint`.
3. For a post that exists, change only that platform's status to `succeeded`. Add its post ID to `external_id` when available.
4. Only when you have confirmed the platform did not create the post, change that platform's status to `failed`. This makes the exact same content eligible for a deliberate retry.
5. Commit the ledger correction to `main`.

If the outcome remains uncertain, leave the status as `unknown`. Do not delete the entry or clear the ledger to force a retry.

### Activation boundary

The first user-verified live publishing test (GitHub Actions run #27 on November 26, 2026) is seeded in the ledger as succeeded for both LinkedIn and Instagram, using the returned platform IDs. Other posts published before duplicate protection was activated are not retroactively recorded. The ledger protects future attempts for identical generated copy and slide text; it does not detect every semantically similar post with different wording.
