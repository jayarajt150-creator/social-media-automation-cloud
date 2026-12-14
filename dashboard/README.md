# SocialOps Dashboard

A read-only Next.js static dashboard for the Social Media Automation Cloud repository, live at:

`https://jayarajt150-creator.github.io/social-media-automation-cloud/`

## Features

- Overview metrics for tracked topics, published posts, unresolved attention items, and active workflows
- 14-day IST publishing activity chart broken down by LinkedIn and Instagram
- Interactive IST dispatch calendar and channel delivery ratios
- Interactive **Post Archive Inspector** drawer showing LinkedIn/Instagram copy, Cloudinary carousel slide previews, and cited article sources
- Searchable publishing activity table with platform, status, and date filters
- Live **Schedule cadence** health check against the Sun · Tue · Thu 17:00 IST cadence
- Recent GitHub Actions workflow runs and repository data-source health
- Asia/Kolkata (IST) timestamps throughout

## How static GitHub Pages loading works

- `next.config.ts` exports a static site (`output: "export"`, `trailingSlash: true`) with `basePath: "/social-media-automation-cloud"` during GitHub Actions builds.
- In the browser, `lib/dashboardData.ts` loads `publishing_ledger.json`, `content_history.json`, and `post_archive.json` directly from the `publishing-state` branch on `raw.githubusercontent.com` (falling back seamlessly to `main` if needed) and fetches recent runs from the public GitHub Actions REST API.
- No publishing credentials or tokens are stored or exposed in the client bundle.

## Run locally

```bash
cd dashboard
npm ci
npm run dev
```

Open http://localhost:3000.

## Deployment

Pushes to `main` touching `dashboard/**` or `.github/workflows/deploy-dashboard.yml` trigger the `Deploy SocialOps Dashboard` workflow (`.github/workflows/deploy-dashboard.yml`), which runs `npm ci`, `npm run lint`, and `npm run build` (`GITHUB_ACTIONS=true`) and deploys `dashboard/out` to GitHub Pages.
