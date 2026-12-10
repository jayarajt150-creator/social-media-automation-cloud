# SocialOps Dashboard

A read-only Next.js static dashboard for the Social Media Automation Cloud repository, live at:

`https://jayarajt150-creator.github.io/social-media-automation-cloud/`

## Features

- Overview metrics for tracked topics, published posts, failed outcomes, and active workflows
- 14-day IST publishing activity chart broken down by LinkedIn and Instagram
- Interactive IST dispatch calendar and channel delivery ratios
- Searchable publishing activity table with platform, status, and date filters
- Recent GitHub Actions workflow runs and repository data-source health
- Asia/Kolkata (IST) timestamps throughout

## How static GitHub Pages loading works

- `next.config.ts` exports a static site (`output: "export"`, `trailingSlash: true`) with `basePath: "/social-media-automation-cloud"` during GitHub Actions builds.
- In the browser, `lib/dashboardData.ts` fetches `data/publishing/publishing_ledger.json` and `data/publishing/content_history.json` directly from `raw.githubusercontent.com` (public, no rate limit) and loads recent runs from the public GitHub Actions REST API (degrading gracefully if unauthenticated IP rate limits apply).
- No publishing credentials or tokens are stored or exposed in the client bundle.

## Run locally

```bash
cd dashboard
npm install
npm run dev
```

Open http://localhost:3000.

## Deployment

Pushes to `main` touching `dashboard/**` or `.github/workflows/deploy-dashboard.yml` trigger the `Deploy SocialOps Dashboard` workflow (`.github/workflows/deploy-dashboard.yml`), which runs `npm run lint` and `npm run build` (`GITHUB_ACTIONS=true`) and deploys `dashboard/out` to GitHub Pages.
