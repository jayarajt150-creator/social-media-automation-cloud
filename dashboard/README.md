# SocialOps Dashboard

A read-only Next.js dashboard for the Social Media Automation Cloud repository.

## Features

- Overview metrics for content records and publishing outcomes
- LinkedIn and Instagram status summaries
- Content topic history
- Searchable publishing activity with platform, status, and date filters
- Recent GitHub Actions workflow runs
- System-health visibility for repository data and archive limitations
- Asia/Kolkata timestamps throughout

## Run locally

```bash
cd dashboard
npm install
cp .env.example .env.local
npm run dev
```

Open http://localhost:3000.

The repository is public, so the dashboard can read the current committed data without a token. For higher GitHub API rate limits, set a fine-grained `GITHUB_TOKEN` with read-only Contents and Actions permissions.

## Deploy to Vercel

Create a Vercel project connected to this repository and set the project Root Directory to `dashboard`. Add `GITHUB_TOKEN` as an encrypted environment variable if desired. No social publishing secrets are required.

## Data limitations discovered in the source repository

- The publishing ledger and content history are committed and can be read reliably.
- The ledger distinguishes `submitted` from `succeeded`; submitted is not independent verification that a post is live.
- The current main branch does not contain a durable research report JSON file.
- The current workflow uploads generated content as an Actions artifact with a 14-day retention period, but the complete post copy is not committed as a permanent archive.
- The dashboard is read-only. It does not trigger workflows or publish social posts.
