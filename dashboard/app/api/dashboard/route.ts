import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const OWNER_REPO = process.env.GITHUB_REPOSITORY || "jayarajt150-creator/social-media-automation-cloud";
const API = "https://api.github.com";
const headers: HeadersInit = {
  Accept: "application/vnd.github+json",
  "X-GitHub-Api-Version": "2022-11-28",
  ...(process.env.GITHUB_TOKEN ? { Authorization: `Bearer ${process.env.GITHUB_TOKEN}` } : {}),
};

async function github<T>(path: string): Promise<T> {
  const response = await fetch(`${API}/repos/${OWNER_REPO}/${path}`, {
    headers,
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(`GitHub API ${response.status}: ${response.statusText}`);
  }
  return response.json() as Promise<T>;
}

type PlatformState = {
  status?: string;
  attempts?: number;
  started_at?: string;
  updated_at?: string;
  finished_at?: string;
  external_id?: string | null;
  permalink?: string | null;
  error?: string | null;
  verification?: string;
};

type LedgerItem = {
  source_topic?: string;
  generated_at?: string;
  platforms?: Record<string, PlatformState>;
};

type WorkflowRun = {
  id: number;
  name: string;
  path: string;
  event: string;
  status: string;
  conclusion: string | null;
  html_url: string;
  head_branch: string;
  run_number: number;
  created_at: string;
  run_started_at?: string;
  updated_at: string;
};

function cleanError(value?: string | null) {
  if (!value) return null;
  try {
    const parsed = JSON.parse(value);
    return parsed.error || parsed.message || value;
  } catch {
    return value;
  }
}

export async function GET() {
  const checkedAt = new Date().toISOString();
  try {
    const [ledger, history, runData] = await Promise.all([
      github<{ updated_at?: string; items?: Record<string, LedgerItem> }>("contents/data/publishing/publishing_ledger.json"),
      github<Array<{ generated_at?: string; topic_title?: string; content_pillar?: string; status?: string }>>("contents/data/publishing/content_history.json"),
      github<{ workflow_runs: WorkflowRun[] }>("actions/runs?per_page=20"),
    ]);

    // The Contents API returns base64 content, not the parsed JSON document.
    const decode = (file: unknown) => {
      const item = file as { content?: string; encoding?: string };
      if (!item?.content) return null;
      return JSON.parse(Buffer.from(item.content.replace(/\n/g, ""), "base64").toString("utf8"));
    };

    const parsedLedger = decode(ledger) as { updated_at?: string; items?: Record<string, LedgerItem> } | null;
    const parsedHistory = decode(history) as Array<{ generated_at?: string; topic_title?: string; content_pillar?: string; status?: string }> | null;
    const parsedRuns = runData.workflow_runs || [];
    const ledgerItems = Object.values(parsedLedger?.items || {});

    const grouped = new Map<string, {
      key: string;
      topic: string;
      generatedAt: string;
      contentPillar?: string;
      platforms: Record<string, PlatformState>;
    }>();

    for (const item of ledgerItems) {
      const topic = item.source_topic || "Untitled content";
      const generatedAt = item.generated_at || "";
      const key = `${topic}::${generatedAt}`;
      const current = grouped.get(key) || { key, topic, generatedAt, platforms: {} };
      Object.assign(current.platforms, item.platforms || {});
      grouped.set(key, current);
    }

    for (const item of parsedHistory || []) {
      const key = `${item.topic_title || "Untitled content"}::${item.generated_at || ""}`;
      const current = grouped.get(key) || {
        key,
        topic: item.topic_title || "Untitled content",
        generatedAt: item.generated_at || "",
        platforms: {},
      };
      current.contentPillar = item.content_pillar;
      grouped.set(key, current);
    }

    const content = [...grouped.values()]
      .sort((a, b) => Date.parse(b.generatedAt || "") - Date.parse(a.generatedAt || ""))
      .map((item) => ({
        ...item,
        platforms: Object.fromEntries(["linkedin", "instagram"].map((platform) => {
          const state = item.platforms[platform] || { status: "not_attempted", attempts: 0 };
          return [platform, { ...state, error: cleanError(state.error) }];
        })),
      }));

    const activity = content.flatMap((item) => Object.entries(item.platforms).map(([platform, state]) => ({
      id: `${item.key}::${platform}`,
      topic: item.topic,
      generatedAt: item.generatedAt,
      platform,
      status: state.status || "unknown",
      attempts: state.attempts || 0,
      updatedAt: state.updated_at || state.finished_at || state.started_at || item.generatedAt,
      permalink: state.permalink || null,
      externalId: state.external_id || null,
      error: state.error || null,
      verification: state.verification || null,
    })).filter((row) => row.attempts > 0 || !["not_attempted", "pending"].includes(row.status)));

    const counts = {
      contentItems: content.length,
      linkedin: { submitted: 0, succeeded: 0, failed: 0, unknown: 0, in_progress: 0, pending: 0 },
      instagram: { submitted: 0, succeeded: 0, failed: 0, unknown: 0, in_progress: 0, pending: 0 },
    };
    for (const item of content) {
      for (const platform of ["linkedin", "instagram"] as const) {
        const status = item.platforms[platform]?.status || "pending";
        if (status in counts[platform]) {
          counts[platform][status as keyof typeof counts[typeof platform]] += 1;
        }
      }
    }

    const latestRun = parsedRuns[0] || null;
    return NextResponse.json({
      checkedAt,
      repository: OWNER_REPO,
      ledgerUpdatedAt: parsedLedger?.updated_at || null,
      counts,
      content,
      activity: activity.sort((a, b) => Date.parse(b.updatedAt || "") - Date.parse(a.updatedAt || "")).slice(0, 60),
      workflows: parsedRuns.map((run) => ({
        id: run.id,
        name: run.name,
        event: run.event,
        status: run.status,
        conclusion: run.conclusion,
        url: run.html_url,
        branch: run.head_branch,
        runNumber: run.run_number,
        createdAt: run.created_at,
        updatedAt: run.updated_at,
      })),
      system: {
        github: "connected",
        latestRun: latestRun ? {
          name: latestRun.name,
          status: latestRun.status,
          conclusion: latestRun.conclusion,
          createdAt: latestRun.created_at,
          url: latestRun.html_url,
        } : null,
        researchReport: {
          available: false,
          message: "No durable research report JSON is currently committed to the repository. Research workflow runs can still be monitored below.",
        },
        contentArchive: {
          fullCopyAvailable: false,
          message: "The repository currently commits topic history and publishing states, not the full generated post copy. GitHub Actions artifacts are temporary (14 days).",
        },
      },
    }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    return NextResponse.json({
      checkedAt,
      error: error instanceof Error ? error.message : "Unable to load dashboard data.",
      repository: OWNER_REPO,
    }, { status: 502, headers: { "Cache-Control": "no-store" } });
  }
}
