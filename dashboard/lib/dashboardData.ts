export type PlatformState = {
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

export type ContentItem = {
  key: string;
  topic: string;
  generatedAt: string;
  contentPillar?: string;
  platforms: Record<string, PlatformState>;
};

export type ActivityItem = {
  id: string;
  topic: string;
  generatedAt: string;
  platform: string;
  status: string;
  attempts: number;
  updatedAt: string;
  permalink: string | null;
  externalId: string | null;
  error: string | null;
  verification: string | null;
};

export type WorkflowRunItem = {
  id: number;
  name: string;
  event: string;
  status: string;
  conclusion: string | null;
  url: string;
  branch: string;
  runNumber: number;
  createdAt: string;
  updatedAt: string;
};

export type DashboardData = {
  checkedAt: string;
  repository: string;
  ledgerUpdatedAt: string | null;
  counts: {
    contentItems: number;
    linkedin: Record<string, number>;
    instagram: Record<string, number>;
  };
  content: ContentItem[];
  activity: ActivityItem[];
  workflows: WorkflowRunItem[];
  system: {
    github: string;
    workflowsNote?: string;
    latestRun: {
      name: string;
      status: string;
      conclusion: string | null;
      createdAt: string;
      url: string;
    } | null;
    researchReport: { available: boolean; message: string };
    contentArchive: { fullCopyAvailable: boolean; message: string };
  };
  error?: string;
};

type LedgerItem = {
  source_topic?: string;
  generated_at?: string;
  platforms?: Record<string, PlatformState>;
};

type LedgerDocument = {
  updated_at?: string;
  items?: Record<string, LedgerItem>;
};

type HistoryRecord = {
  generated_at?: string;
  topic_title?: string;
  content_pillar?: string;
  status?: string;
};

type GitHubWorkflowRun = {
  id: number;
  name: string;
  event: string;
  status: string;
  conclusion: string | null;
  html_url: string;
  head_branch: string;
  run_number: number;
  created_at: string;
  updated_at: string;
};

const OWNER_REPO =
  process.env.NEXT_PUBLIC_GITHUB_REPOSITORY ||
  "jayarajt150-creator/social-media-automation-cloud";
const BRANCH = process.env.NEXT_PUBLIC_GITHUB_BRANCH || "main";
const RAW_BASE = `https://raw.githubusercontent.com/${OWNER_REPO}/${BRANCH}`;
const API_BASE = `https://api.github.com/repos/${OWNER_REPO}`;

function cleanError(value?: string | null): string | null {
  if (!value) return null;
  try {
    const parsed = JSON.parse(value) as { error?: string; message?: string };
    return parsed.error || parsed.message || value;
  } catch {
    return value;
  }
}

async function fetchRawJson<T>(relativePath: string): Promise<T> {
  // Plain GET with no custom headers avoids CORS preflight failures on raw.githubusercontent.com.
  const response = await fetch(`${RAW_BASE}/${relativePath}`, {
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(`Could not load ${relativePath} (${response.status})`);
  }
  return (await response.json()) as T;
}

export async function fetchDashboardData(): Promise<DashboardData> {
  const checkedAt = new Date().toISOString();

  const [parsedLedger, parsedHistory] = await Promise.all([
    fetchRawJson<LedgerDocument>("data/publishing/publishing_ledger.json"),
    fetchRawJson<HistoryRecord[]>("data/publishing/content_history.json"),
  ]);

  let parsedRuns: GitHubWorkflowRun[] = [];
  let githubStatus = "connected";
  let workflowsNote: string | undefined;

  try {
    const runResponse = await fetch(`${API_BASE}/actions/runs?per_page=20`, {
      headers: { Accept: "application/vnd.github+json" },
      cache: "no-store",
    });
    if (runResponse.status === 403 || runResponse.status === 429) {
      githubStatus = "rate_limited";
      workflowsNote =
        "GitHub API rate limit reached for this IP. Ledger and topic history remain live.";
    } else if (!runResponse.ok) {
      githubStatus = "degraded";
      workflowsNote = `GitHub Actions returned status ${runResponse.status}. Ledger and topic history remain live.`;
    } else {
      const runJson = (await runResponse.json()) as {
        workflow_runs?: GitHubWorkflowRun[];
      };
      parsedRuns = runJson.workflow_runs || [];
    }
  } catch {
    githubStatus = "degraded";
    workflowsNote =
      "GitHub Actions runs could not be reached. Ledger and topic history remain live.";
  }

  const ledgerItems = Object.values(parsedLedger?.items || {});
  const grouped = new Map<string, ContentItem>();

  for (const item of ledgerItems) {
    const topic = item.source_topic || "Untitled content";
    const generatedAt = item.generated_at || "";
    const key = `${topic}::${generatedAt}`;
    const current = grouped.get(key) || {
      key,
      topic,
      generatedAt,
      platforms: {},
    };
    Object.assign(current.platforms, item.platforms || {});
    grouped.set(key, current);
  }

  for (const item of parsedHistory || []) {
    const topic = item.topic_title || "Untitled content";
    const generatedAt = item.generated_at || "";
    const key = `${topic}::${generatedAt}`;
    const current = grouped.get(key) || {
      key,
      topic,
      generatedAt,
      platforms: {},
    };
    current.contentPillar = item.content_pillar;
    grouped.set(key, current);
  }

  const content = [...grouped.values()]
    .sort((a, b) => Date.parse(b.generatedAt || "") - Date.parse(a.generatedAt || ""))
    .map((item) => ({
      ...item,
      platforms: Object.fromEntries(
        ["linkedin", "instagram"].map((platform) => {
          const state = item.platforms[platform] || {
            status: "not_attempted",
            attempts: 0,
          };
          return [platform, { ...state, error: cleanError(state.error) }];
        }),
      ),
    }));

  const activity: ActivityItem[] = content
    .flatMap((item) =>
      Object.entries(item.platforms)
        .map(([platform, state]) => ({
          id: `${item.key}::${platform}`,
          topic: item.topic,
          generatedAt: item.generatedAt,
          platform,
          status: state.status || "unknown",
          attempts: state.attempts || 0,
          updatedAt:
            state.updated_at ||
            state.finished_at ||
            state.started_at ||
            item.generatedAt,
          permalink: state.permalink || null,
          externalId: state.external_id || null,
          error: state.error || null,
          verification: state.verification || null,
        }))
        .filter(
          (row) =>
            row.attempts > 0 ||
            !["not_attempted", "pending"].includes(row.status),
        ),
    )
    .sort((a, b) => Date.parse(b.updatedAt || "") - Date.parse(a.updatedAt || ""))
    .slice(0, 60);

  const counts = {
    contentItems: content.length,
    linkedin: {
      submitted: 0,
      succeeded: 0,
      failed: 0,
      unknown: 0,
      in_progress: 0,
      pending: 0,
    },
    instagram: {
      submitted: 0,
      succeeded: 0,
      failed: 0,
      unknown: 0,
      in_progress: 0,
      pending: 0,
    },
  };

  for (const item of content) {
    for (const platform of ["linkedin", "instagram"] as const) {
      const status = item.platforms[platform]?.status || "pending";
      if (status in counts[platform]) {
        counts[platform][status as keyof (typeof counts)[typeof platform]] += 1;
      }
    }
  }

  const latestRun = parsedRuns[0] || null;

  return {
    checkedAt,
    repository: OWNER_REPO,
    ledgerUpdatedAt: parsedLedger?.updated_at || null,
    counts,
    content,
    activity,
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
      github: githubStatus,
      workflowsNote,
      latestRun: latestRun
        ? {
            name: latestRun.name,
            status: latestRun.status,
            conclusion: latestRun.conclusion,
            createdAt: latestRun.created_at,
            url: latestRun.html_url,
          }
        : null,
      researchReport: {
        available: false,
        message:
          "No durable research report JSON is committed to the repository. Research runs appear in workflow history.",
      },
      contentArchive: {
        fullCopyAvailable: false,
        message:
          "Topic history and publishing states are durable; full carousel assets stay in Actions artifacts for 14 days.",
      },
    },
  };
}
