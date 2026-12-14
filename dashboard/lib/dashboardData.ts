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
  verified_at?: string;
};

export type ArchiveLinkedInCopy = {
  hook?: string;
  body?: string;
  cta?: string;
  hashtags?: string[];
  poster_url?: string | null;
};

export type ArchiveInstagramSlide = {
  headline: string;
  body: string;
};

export type ArchiveInstagramCopy = {
  caption?: string;
  hashtags?: string[];
  slides?: ArchiveInstagramSlide[];
  slide_urls?: string[];
};

export type ContentItem = {
  key: string;
  topic: string;
  generatedAt: string;
  contentPillar?: string;
  theme?: string;
  sourceUrls: string[];
  posterUrl: string | null;
  slideUrls: string[];
  linkedinCopy: ArchiveLinkedInCopy | null;
  instagramCopy: ArchiveInstagramCopy | null;
  platforms: Record<string, PlatformState>;
};

export type ActivityItem = {
  id: string;
  contentKey: string;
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

export type ScheduleCadenceHealth = {
  status: "on_schedule" | "overdue" | "awaiting_first_run";
  nextDispatchIST: string;
  hoursSinceLastPublish: number | null;
  message: string;
};

export type DashboardData = {
  checkedAt: string;
  repository: string;
  stateBranch: string;
  ledgerUpdatedAt: string | null;
  needsAttentionCount: number;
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
    scheduleCadence: ScheduleCadenceHealth;
    contentArchive: {
      fullCopyAvailable: boolean;
      archivedCount: number;
      richPreviewCount: number;
      message: string;
    };
  };
  error?: string;
};

type LedgerItem = {
  source_topic?: string;
  generated_at?: string;
  content_pillar?: string;
  source_urls?: string[];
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
  theme?: string;
  status?: string;
  source_urls?: string[];
};

type PostArchiveRecord = {
  topic?: string;
  generated_at?: string;
  content_pillar?: string;
  theme?: string;
  source_urls?: string[];
  linkedin?: ArchiveLinkedInCopy;
  instagram?: ArchiveInstagramCopy;
};

type PostArchiveDocument = {
  version?: number;
  updated_at?: string;
  items?: PostArchiveRecord[];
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
const MAIN_BRANCH = process.env.NEXT_PUBLIC_GITHUB_BRANCH || "main";
const STATE_BRANCH =
  process.env.NEXT_PUBLIC_GITHUB_STATE_BRANCH || "publishing-state";
const RAW_STATE_BASE = `https://raw.githubusercontent.com/${OWNER_REPO}/${STATE_BRANCH}`;
const RAW_MAIN_BASE = `https://raw.githubusercontent.com/${OWNER_REPO}/${MAIN_BRANCH}`;
const API_BASE = `https://api.github.com/repos/${OWNER_REPO}`;

const IST_OFFSET_MS = 330 * 60_000;
const SCHEDULE_DAYS = new Set([0, 2, 4]); // Sun, Tue, Thu

function cleanError(value?: string | null): string | null {
  if (!value) return null;
  try {
    const parsed = JSON.parse(value) as { error?: string; message?: string };
    return parsed.error || parsed.message || value;
  } catch {
    return value;
  }
}

async function fetchRawJsonWithFallback<T>(
  relativePath: string,
  optional = false,
): Promise<{ data: T | null; sourceBranch: string }> {
  const candidates: Array<{ base: string; branch: string }> = [
    { base: RAW_STATE_BASE, branch: STATE_BRANCH },
  ];
  if (STATE_BRANCH !== MAIN_BRANCH) {
    candidates.push({ base: RAW_MAIN_BASE, branch: MAIN_BRANCH });
  }

  let lastStatus = 0;
  for (const candidate of candidates) {
    try {
      // Plain GET with no custom headers avoids CORS preflight failures on raw.githubusercontent.com.
      const response = await fetch(`${candidate.base}/${relativePath}`, {
        cache: "no-store",
      });
      if (response.ok) {
        return {
          data: (await response.json()) as T,
          sourceBranch: candidate.branch,
        };
      }
      lastStatus = response.status;
    } catch {
      lastStatus = 0;
    }
  }

  if (optional) {
    return { data: null, sourceBranch: MAIN_BRANCH };
  }
  throw new Error(
    `Could not load ${relativePath} (${lastStatus || "network error"})`,
  );
}

function computeNextDispatchIST(now: Date): string {
  const istNow = new Date(now.getTime() + IST_OFFSET_MS);
  for (let dayOffset = 0; dayOffset <= 7; dayOffset++) {
    const probe = new Date(
      Date.UTC(
        istNow.getUTCFullYear(),
        istNow.getUTCMonth(),
        istNow.getUTCDate() + dayOffset,
        17,
        0,
        0,
      ),
    );
    const weekday = probe.getUTCDay();
    if (!SCHEDULE_DAYS.has(weekday)) continue;
    const utcTimestamp = probe.getTime() - IST_OFFSET_MS;
    if (utcTimestamp > now.getTime()) {
      const target = new Date(utcTimestamp);
      const dayPart = new Intl.DateTimeFormat("en-IN", {
        weekday: "short",
        day: "2-digit",
        month: "short",
        timeZone: "Asia/Kolkata",
      }).format(target);
      return `${dayPart} · 17:00 IST`;
    }
  }
  return "Sun · Tue · Thu · 17:00 IST";
}

function computeScheduleCadence(
  activity: ActivityItem[],
  now: Date,
): ScheduleCadenceHealth {
  const nextDispatchIST = computeNextDispatchIST(now);
  const lastPublished = activity.find((item) =>
    ["submitted", "succeeded"].includes(item.status),
  );
  if (!lastPublished) {
    return {
      status: "awaiting_first_run",
      nextDispatchIST,
      hoursSinceLastPublish: null,
      message: `Next dispatch: ${nextDispatchIST}. No completed submissions recorded yet.`,
    };
  }
  const lastMs = Date.parse(lastPublished.updatedAt || lastPublished.generatedAt);
  const hours = Number.isNaN(lastMs)
    ? null
    : Math.max(0, Math.round((now.getTime() - lastMs) / 3_600_000));
  // Max gap between Thu 17:00 IST and Sun 17:00 IST is 72h; allow 8h buffer -> 80h.
  const overdue = hours !== null && hours > 80;
  return {
    status: overdue ? "overdue" : "on_schedule",
    nextDispatchIST,
    hoursSinceLastPublish: hours,
    message: overdue
      ? `Last publish was ${hours}h ago (>80h cadence threshold). Next slot: ${nextDispatchIST}.`
      : `Last publish ${hours ?? 0}h ago · Next slot: ${nextDispatchIST}`,
  };
}

function computeNeedsAttention(content: ContentItem[]): number {
  let unresolved = 0;
  const latestByTopicPlatform = new Map<
    string,
    { status: string; ts: number }
  >();

  for (const item of content) {
    const topicKey = item.topic.trim().toLowerCase();
    for (const platform of ["linkedin", "instagram"] as const) {
      const state = item.platforms[platform];
      if (!state) continue;
      const status = state.status || "not_attempted";
      if (status === "unknown" || status === "in_progress") {
        unresolved += 1;
      }
      if (
        ["submitted", "succeeded", "failed", "unknown", "in_progress"].includes(
          status,
        )
      ) {
        const ts = Date.parse(
          state.updated_at ||
            state.finished_at ||
            state.started_at ||
            item.generatedAt ||
            "",
        );
        const safeTs = Number.isNaN(ts) ? 0 : ts;
        const composite = `${topicKey}::${platform}`;
        const prev = latestByTopicPlatform.get(composite);
        if (!prev || safeTs >= prev.ts) {
          latestByTopicPlatform.set(composite, { status, ts: safeTs });
        }
      }
    }
  }

  let latestFailed = 0;
  for (const latest of latestByTopicPlatform.values()) {
    if (latest.status === "failed") {
      latestFailed += 1;
    }
  }
  return unresolved + latestFailed;
}

function hasRichCopy(record: PostArchiveRecord): boolean {
  const hasLi = Boolean(record.linkedin?.hook || record.linkedin?.body);
  const hasIg = Boolean(
    record.instagram?.caption ||
      (record.instagram?.slides && record.instagram.slides.length > 0) ||
      (record.instagram?.slide_urls && record.instagram.slide_urls.length > 0),
  );
  return hasLi || hasIg;
}

export async function fetchDashboardData(): Promise<DashboardData> {
  const now = new Date();
  const checkedAt = now.toISOString();

  const [ledgerRes, historyRes, archiveRes] = await Promise.all([
    fetchRawJsonWithFallback<LedgerDocument>("data/publishing/publishing_ledger.json"),
    fetchRawJsonWithFallback<HistoryRecord[]>("data/publishing/content_history.json"),
    fetchRawJsonWithFallback<PostArchiveDocument>(
      "data/publishing/post_archive.json",
      true,
    ),
  ]);

  const parsedLedger = ledgerRes.data;
  const parsedHistory = historyRes.data || [];
  const parsedArchive = archiveRes.data;
  const activeStateBranch = ledgerRes.sourceBranch;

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

  const ensureEntry = (topic: string, generatedAt: string): ContentItem => {
    const key = `${topic}::${generatedAt}`;
    const existing = grouped.get(key);
    if (existing) return existing;
    const created: ContentItem = {
      key,
      topic,
      generatedAt,
      sourceUrls: [],
      posterUrl: null,
      slideUrls: [],
      linkedinCopy: null,
      instagramCopy: null,
      platforms: {},
    };
    grouped.set(key, created);
    return created;
  };

  for (const item of ledgerItems) {
    const topic = item.source_topic || "Untitled content";
    const generatedAt = item.generated_at || "";
    const current = ensureEntry(topic, generatedAt);
    if (item.content_pillar && !current.contentPillar) {
      current.contentPillar = item.content_pillar;
    }
    if (Array.isArray(item.source_urls) && item.source_urls.length > 0 && current.sourceUrls.length === 0) {
      current.sourceUrls = item.source_urls.filter((u) => typeof u === "string");
    }
    Object.assign(current.platforms, item.platforms || {});
  }

  for (const item of parsedHistory) {
    const topic = item.topic_title || "Untitled content";
    const generatedAt = item.generated_at || "";
    const current = ensureEntry(topic, generatedAt);
    if (item.content_pillar) current.contentPillar = item.content_pillar;
    if (item.theme) current.theme = item.theme;
    if (Array.isArray(item.source_urls) && item.source_urls.length > 0 && current.sourceUrls.length === 0) {
      current.sourceUrls = item.source_urls.filter((u) => typeof u === "string");
    }
  }

  const archiveRecords = Array.isArray(parsedArchive?.items)
    ? parsedArchive.items
    : [];
  let richPreviewCount = 0;

  for (const rec of archiveRecords) {
    if (hasRichCopy(rec)) richPreviewCount += 1;
    const topic = rec.topic || "Untitled content";
    const generatedAt = rec.generated_at || "";
    const current = ensureEntry(topic, generatedAt);
    if (rec.content_pillar && !current.contentPillar) {
      current.contentPillar = rec.content_pillar;
    }
    if (rec.theme && !current.theme) current.theme = rec.theme;
    if (Array.isArray(rec.source_urls) && rec.source_urls.length > 0) {
      current.sourceUrls = rec.source_urls.filter((u) => typeof u === "string");
    }
    if (rec.linkedin && (rec.linkedin.hook || rec.linkedin.body || rec.linkedin.poster_url)) {
      current.linkedinCopy = rec.linkedin;
      current.posterUrl = rec.linkedin.poster_url || null;
    }
    if (
      rec.instagram &&
      (rec.instagram.caption ||
        (rec.instagram.slides && rec.instagram.slides.length > 0) ||
        (rec.instagram.slide_urls && rec.instagram.slide_urls.length > 0))
    ) {
      current.instagramCopy = rec.instagram;
      current.slideUrls = Array.isArray(rec.instagram.slide_urls)
        ? rec.instagram.slide_urls
        : [];
    }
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
          contentKey: item.key,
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

  const needsAttentionCount = computeNeedsAttention(content);
  const scheduleCadence = computeScheduleCadence(activity, now);
  const latestRun = parsedRuns[0] || null;

  return {
    checkedAt,
    repository: OWNER_REPO,
    stateBranch: activeStateBranch,
    ledgerUpdatedAt: parsedLedger?.updated_at || null,
    needsAttentionCount,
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
      scheduleCadence,
      contentArchive: {
        fullCopyAvailable: richPreviewCount > 0,
        archivedCount: archiveRecords.length,
        richPreviewCount,
        message:
          richPreviewCount > 0
            ? `${archiveRecords.length} topics indexed (${richPreviewCount} with durable copy and Cloudinary slide previews).`
            : `${archiveRecords.length} topics indexed in post_archive.json; new runs automatically persist full copy and slide URLs.`,
      },
    },
  };
}
