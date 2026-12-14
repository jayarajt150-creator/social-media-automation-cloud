"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertCircle,
  Archive,
  ArrowUpRight,
  CalendarDays,
  Check,
  Clock,
  Copy,
  Eye,
  FileText,
  GitBranch,
  History,
  LayoutGrid,
  Link2,
  RefreshCw,
  Search,
  Send,
  Share2,
  X,
} from "lucide-react";
import {
  ContentItem,
  DashboardData,
  fetchDashboardData,
} from "@/lib/dashboardData";

const NAV_ITEMS = [
  { id: "overview", label: "Overview", icon: LayoutGrid },
  { id: "calendar", label: "Activity & calendar", icon: CalendarDays },
  { id: "content", label: "Content library", icon: FileText },
  { id: "publishing", label: "Publishing history", icon: History },
  { id: "workflows", label: "Workflow runs", icon: GitBranch },
  { id: "health", label: "System health", icon: Activity },
] as const;

const fmtIST = (value?: string | null, withTime = true): string => {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const datePart = new Intl.DateTimeFormat("en-IN", {
    day: "2-digit",
    month: "short",
    timeZone: "Asia/Kolkata",
  }).format(date);
  if (!withTime) return datePart;
  const timePart = new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "Asia/Kolkata",
  }).format(date);
  return `${datePart} · ${timePart} IST`;
};

const dateKeyIST = (value?: string | null): string => {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
};

const statusLabel = (value?: string | null): string => {
  const raw = (value || "unknown").toLowerCase().replaceAll("_", " ");
  if (raw === "rate limited") return "Rate limited";
  if (raw === "on schedule") return "On schedule";
  if (raw === "awaiting first run") return "Awaiting run";
  return raw.charAt(0).toUpperCase() + raw.slice(1);
};

const formatPillar = (value?: string): string => {
  if (!value) return "Content topic";
  const lower = value.toLowerCase();
  const formatted = lower.charAt(0).toUpperCase() + lower.slice(1);
  return formatted.replace(/\bai\b/gi, "AI").replace(/\bseo\b/gi, "SEO");
};

function StatusTag({ value }: { value?: string | null }) {
  const status = (value || "unknown").toLowerCase();
  return (
    <span className={`status-tag status-${status}`}>
      <span className="status-dot" aria-hidden="true" />
      {statusLabel(status)}
    </span>
  );
}

function MetricCard({
  label,
  value,
  detail,
  tone = "default",
}: {
  label: string;
  value: number | string;
  detail: string;
  tone?: "default" | "accent" | "danger";
}) {
  const valueClass =
    tone === "accent"
      ? "metric-value accent"
      : tone === "danger"
        ? "metric-value danger"
        : "metric-value";

  return (
    <article className="metric-card">
      <span className="metric-label">{label}</span>
      <strong className={valueClass}>{value}</strong>
      <span className="metric-detail">{detail}</span>
    </article>
  );
}

function BrandMark() {
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
    >
      <rect
        x="2.5"
        y="2.5"
        width="6"
        height="6"
        rx="1.5"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <rect
        x="11.5"
        y="2.5"
        width="6"
        height="6"
        rx="1.5"
        fill="currentColor"
      />
      <rect
        x="2.5"
        y="11.5"
        width="6"
        height="6"
        rx="1.5"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M11.5 14.5H17.5M14.5 11.5V17.5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

function PostInspectorDrawer({
  item,
  onClose,
}: {
  item: ContentItem | null;
  onClose: () => void;
}) {
  const [copiedKey, setCopiedKey] = useState<string>("");

  useEffect(() => {
    if (!item) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [item, onClose]);

  if (!item) return null;

  const fullLinkedinText = item.linkedinCopy
    ? [
        item.linkedinCopy.hook,
        item.linkedinCopy.body,
        item.linkedinCopy.cta,
        (item.linkedinCopy.hashtags || []).join(" "),
      ]
        .filter(Boolean)
        .join("\n\n")
    : "";

  const fullInstagramText = item.instagramCopy
    ? [
        item.instagramCopy.caption,
        (item.instagramCopy.hashtags || []).join(" "),
      ]
        .filter(Boolean)
        .join("\n\n")
    : "";

  const copyText = async (key: string, text: string) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(""), 1600);
    } catch {
      setCopiedKey("");
    }
  };

  return (
    <div
      className="drawer-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside
        className="drawer-panel"
        role="dialog"
        aria-modal="true"
        aria-label="Post archive details"
      >
        <header className="drawer-header">
          <div className="drawer-title-wrap">
            <span className="drawer-kicker">
              {formatPillar(item.contentPillar)} ·{" "}
              <span className="mono">{fmtIST(item.generatedAt)}</span>
            </span>
            <h2>{item.topic}</h2>
          </div>
          <button
            type="button"
            className="secondary-button"
            onClick={onClose}
            aria-label="Close inspector"
          >
            <X size={16} strokeWidth={1.5} aria-hidden="true" />
            <span>Close</span>
          </button>
        </header>

        <div className="drawer-body">
          <section className="drawer-section">
            <h3>Platform delivery</h3>
            <div className="drawer-platforms">
              {(["linkedin", "instagram"] as const).map((channel) => {
                const state = item.platforms[channel];
                return (
                  <div className="drawer-platform-card" key={channel}>
                    <div className="drawer-platform-top">
                      <strong>
                        {channel === "linkedin" ? "LinkedIn" : "Instagram"}
                      </strong>
                      <StatusTag value={state?.status} />
                    </div>
                    <div className="drawer-platform-meta mono">
                      <span>Attempts: {state?.attempts ?? 0}</span>
                      {state?.external_id && (
                        <span>ID: {state.external_id}</span>
                      )}
                      {state?.verification && (
                        <span>Check: {state.verification}</span>
                      )}
                    </div>
                    {state?.permalink && (
                      <a
                        className="inline-link"
                        href={state.permalink}
                        target="_blank"
                        rel="noreferrer"
                      >
                        <span>Open live post</span>
                        <ArrowUpRight
                          size={14}
                          strokeWidth={1.5}
                          aria-hidden="true"
                        />
                      </a>
                    )}
                    {state?.error && (
                      <p className="drawer-error">{state.error}</p>
                    )}
                  </div>
                );
              })}
            </div>
          </section>

          {(item.slideUrls.length > 0 || item.posterUrl) && (
            <section className="drawer-section">
              <h3>Rendered visuals</h3>
              <div className="preview-grid">
                {item.posterUrl && (
                  <a
                    href={item.posterUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="preview-card"
                  >
                    <img src={item.posterUrl} alt="LinkedIn poster preview" />
                    <span>LinkedIn poster</span>
                  </a>
                )}
                {item.slideUrls.map((url, idx) => (
                  <a
                    key={url}
                    href={url}
                    target="_blank"
                    rel="noreferrer"
                    className="preview-card"
                  >
                    <img src={url} alt={`Instagram slide ${idx + 1}`} />
                    <span>Slide {idx + 1}</span>
                  </a>
                ))}
              </div>
            </section>
          )}

          {item.instagramCopy?.slides && item.instagramCopy.slides.length > 0 && (
            <section className="drawer-section">
              <h3>Carousel slide copy</h3>
              <div className="slide-text-list">
                {item.instagramCopy.slides.map((slide, idx) => (
                  <div className="slide-text-card" key={idx}>
                    <span className="mono slide-index">Slide {idx + 1}</span>
                    <strong>{slide.headline}</strong>
                    <p>{slide.body}</p>
                  </div>
                ))}
              </div>
            </section>
          )}

          {fullLinkedinText && (
            <section className="drawer-section">
              <div className="drawer-section-head">
                <h3>LinkedIn post copy</h3>
                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => void copyText("linkedin", fullLinkedinText)}
                >
                  <Copy size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>{copiedKey === "linkedin" ? "Copied" : "Copy"}</span>
                </button>
              </div>
              <pre className="copy-block">{fullLinkedinText}</pre>
            </section>
          )}

          {fullInstagramText && (
            <section className="drawer-section">
              <div className="drawer-section-head">
                <h3>Instagram caption</h3>
                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => void copyText("instagram", fullInstagramText)}
                >
                  <Copy size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>{copiedKey === "instagram" ? "Copied" : "Copy"}</span>
                </button>
              </div>
              <pre className="copy-block">{fullInstagramText}</pre>
            </section>
          )}

          {!fullLinkedinText &&
            !fullInstagramText &&
            item.slideUrls.length === 0 && (
              <section className="drawer-section">
                <div className="archive-note">
                  Full copy and Cloudinary slide previews are archived
                  automatically on <code>post_archive.json</code> for runs
                  published after archive tracking was enabled.
                </div>
              </section>
            )}

          {item.sourceUrls.length > 0 && (
            <section className="drawer-section">
              <h3>Cited sources</h3>
              <ul className="source-link-list">
                {item.sourceUrls.map((url) => (
                  <li key={url}>
                    <a
                      className="inline-link"
                      href={url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <Link2 size={14} strokeWidth={1.5} aria-hidden="true" />
                      <span>{url}</span>
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </aside>
    </div>
  );
}

export default function DashboardPage() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lastRefresh, setLastRefresh] = useState("");
  const [query, setQuery] = useState("");
  const [platform, setPlatform] = useState("all");
  const [status, setStatus] = useState("all");
  const [selectedDate, setSelectedDate] = useState("");
  const [activeSection, setActiveSection] = useState<string>("overview");
  const [hoveredDayKey, setHoveredDayKey] = useState<string | null>(null);
  const [selectedContentKey, setSelectedContentKey] = useState<string | null>(
    null,
  );

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const nextData = await fetchDashboardData();
      setData(nextData);
      setError("");
      setLastRefresh(new Date().toISOString());
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not load dashboard data",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const sections = NAV_ITEMS.map((item) =>
      document.getElementById(item.id),
    ).filter((el): el is HTMLElement => Boolean(el));
    if (!sections.length || typeof IntersectionObserver === "undefined") return;

    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (visible?.target.id) {
          setActiveSection(visible.target.id);
        }
      },
      { rootMargin: "-20% 0px -65% 0px", threshold: [0.1, 0.4] },
    );

    for (const section of sections) observer.observe(section);
    return () => observer.disconnect();
  }, []);

  const contentByKey = useMemo(() => {
    const map = new Map<string, ContentItem>();
    for (const item of data?.content || []) {
      map.set(item.key, item);
    }
    return map;
  }, [data]);

  const selectedContent = selectedContentKey
    ? contentByKey.get(selectedContentKey) || null
    : null;

  const filteredActivity = useMemo(
    () =>
      (data?.activity || []).filter((item) => {
        const matchesQuery =
          !query || item.topic.toLowerCase().includes(query.toLowerCase());
        const matchesPlatform =
          platform === "all" || item.platform === platform;
        const matchesStatus = status === "all" || item.status === status;
        const matchesDate =
          !selectedDate ||
          dateKeyIST(item.updatedAt || item.generatedAt) === selectedDate;
        return (
          matchesQuery && matchesPlatform && matchesStatus && matchesDate
        );
      }),
    [data, query, platform, status, selectedDate],
  );

  const attemptList = data?.activity || [];
  const publishedCount = attemptList.filter((item) =>
    ["submitted", "succeeded"].includes(item.status),
  ).length;
  const attentionCount = data?.needsAttentionCount ?? 0;
  const activeCount = (data?.workflows || []).filter(
    (run) => run.status === "in_progress" || run.status === "queued",
  ).length;
  const publishRate =
    attemptList.length > 0
      ? Math.round((publishedCount / attemptList.length) * 100)
      : 0;
  const latestRun = data?.system.latestRun;
  const activeNavLabel =
    NAV_ITEMS.find((item) => item.id === activeSection)?.label || "Overview";

  const calendar = useMemo(() => {
    const now = new Date();
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "numeric",
      day: "numeric",
    }).formatToParts(now);
    const part = (type: string) =>
      Number(parts.find((item) => item.type === type)?.value || 0);
    const year = part("year");
    const month = part("month") - 1;
    const today = part("day");
    const first = new Date(Date.UTC(year, month, 1));
    const offset = first.getUTCDay();
    const daysInMonth = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();

    const cells = Array.from(
      { length: Math.ceil((offset + daysInMonth) / 7) * 7 },
      (_, index) => {
        const day = index - offset + 1;
        if (day < 1 || day > daysInMonth) {
          return { day: null as number | null, date: "", count: 0 };
        }
        const date = `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
        const count = (data?.activity || []).filter(
          (item) =>
            dateKeyIST(item.updatedAt || item.generatedAt) === date &&
            ["submitted", "succeeded", "failed", "unknown"].includes(
              item.status,
            ),
        ).length;
        return { day, date, count };
      },
    );

    const label = new Intl.DateTimeFormat("en-IN", {
      month: "long",
      year: "numeric",
      timeZone: "Asia/Kolkata",
    }).format(now);
    const todayKey = `${year}-${String(month + 1).padStart(2, "0")}-${String(today).padStart(2, "0")}`;

    return { label, today: todayKey, cells };
  }, [data]);

  const activitySeries = useMemo(() => {
    const days = Array.from({ length: 14 }, (_, index) => {
      const date = new Date(Date.now() - (13 - index) * 86_400_000);
      const key = dateKeyIST(date.toISOString());
      const dayNumber = new Intl.DateTimeFormat("en-IN", {
        day: "2-digit",
        timeZone: "Asia/Kolkata",
      }).format(date);
      const fullLabel = fmtIST(date.toISOString(), false);

      const matches = (data?.activity || []).filter(
        (item) =>
          dateKeyIST(item.updatedAt || item.generatedAt) === key &&
          ["submitted", "succeeded"].includes(item.status),
      );
      const linkedin = matches.filter((m) => m.platform === "linkedin").length;
      const instagram = matches.filter(
        (m) => m.platform === "instagram",
      ).length;

      return {
        key,
        dayNumber,
        fullLabel,
        linkedin,
        instagram,
        total: linkedin + instagram,
      };
    });

    const peak = Math.max(
      2,
      ...days.map((d) => Math.max(d.linkedin, d.instagram)),
    );
    const niceMax = Math.ceil(peak / 2) * 2;
    const yTicks = [niceMax, Math.round(niceMax / 2), 0];

    return { days, niceMax, yTicks };
  }, [data]);

  const activeDay =
    activitySeries.days.find((d) => d.key === hoveredDayKey) ||
    [...activitySeries.days].reverse().find((d) => d.total > 0) ||
    activitySeries.days[activitySeries.days.length - 1];

  const repoPath =
    data?.repository || "jayarajt150-creator/social-media-automation-cloud";

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">
            <BrandMark />
          </div>
          <div className="brand-text">
            <span className="brand-title">SocialOps</span>
            <span className="brand-sub">Publishing monitor</span>
          </div>
        </div>

        <div className="sidebar-label">Monitor</div>
        <nav aria-label="Dashboard sections">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activeSection === item.id;
            return (
              <a
                key={item.id}
                href={`#${item.id}`}
                className={`nav-link ${isActive ? "active" : ""}`}
                onClick={() => setActiveSection(item.id)}
              >
                <Icon size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>{item.label}</span>
              </a>
            );
          })}
        </nav>

        <div className="sidebar-bottom">
          <div className="connection">
            <span
              className={`live-dot ${data?.system.github === "rate_limited" || data?.system.github === "degraded" ? "warn" : ""}`}
              aria-hidden="true"
            />
            <span>
              {data?.system.github === "rate_limited"
                ? "Ledger live · API limited"
                : `Branch: ${data?.stateBranch || "publishing-state"}`}
            </span>
          </div>
          <div className="repo-name">{repoPath}</div>
          <a
            className="sidebar-repo-link"
            href={`https://github.com/${repoPath}`}
            target="_blank"
            rel="noreferrer"
          >
            <span>Open repository</span>
            <ArrowUpRight size={14} strokeWidth={1.5} aria-hidden="true" />
          </a>
        </div>
      </aside>

      <section className="main-panel">
        <header className="topbar">
          <div className="breadcrumb">
            <span>SocialOps</span>
            <span className="breadcrumb-sep">/</span>
            <span className="breadcrumb-current">{activeNavLabel}</span>
          </div>

          <div className="top-actions">
            <span className="timecode-live">
              <span className="live-dot" aria-hidden="true" />
              {lastRefresh ? `Updated ${fmtIST(lastRefresh)}` : "Loading ledger"}
            </span>
            <button
              type="button"
              className="refresh-button"
              onClick={() => void refresh()}
              disabled={loading}
            >
              <RefreshCw
                size={16}
                strokeWidth={1.5}
                className={loading ? "spin" : ""}
                aria-hidden="true"
              />
              <span>{loading ? "Refreshing" : "Refresh"}</span>
            </button>
          </div>
        </header>

        <div className="page-content">
          <section className="page-header" id="overview">
            <div>
              <h1>Publishing overview</h1>
              <p className="page-subtitle">
                Automated LinkedIn and Instagram carousel ledger in India Standard Time
              </p>
            </div>
            <div className="schedule-badge">
              <Clock size={16} strokeWidth={1.5} aria-hidden="true" />
              <span>
                {data?.system.scheduleCadence.nextDispatchIST
                  ? `Next: ${data.system.scheduleCadence.nextDispatchIST}`
                  : "Sun · Tue · Thu · 17:00 IST"}
              </span>
            </div>
          </section>

          {error && (
            <div className="error-banner" role="alert">
              <div className="error-banner-copy">
                <strong>Could not refresh dashboard</strong>
                <span>{error}</span>
              </div>
              <button
                type="button"
                className="secondary-button"
                onClick={() => void refresh()}
              >
                Retry
              </button>
            </div>
          )}

          <section className="metrics-grid" aria-label="Summary counts">
            <MetricCard
              label="Content topics"
              value={data?.counts.contentItems ?? "—"}
              detail="Tracked in history and ledger"
            />
            <MetricCard
              label="Published posts"
              value={publishedCount}
              detail={
                attemptList.length > 0
                  ? `${publishRate}% of ${attemptList.length} platform attempts`
                  : "No platform attempts recorded"
              }
              tone="accent"
            />
            <MetricCard
              label="Needs attention"
              value={attentionCount}
              detail={
                attentionCount > 0
                  ? "Unresolved or latest failed"
                  : "All unresolved items cleared"
              }
              tone={attentionCount > 0 ? "danger" : "default"}
            />
            <MetricCard
              label="Active workflows"
              value={activeCount}
              detail={
                activeCount > 0 ? "Queued or running now" : "Idle on schedule"
              }
            />
          </section>

          <section className="moments-grid" id="calendar">
            <article className="panel chart-panel">
              <div className="panel-heading">
                <div>
                  <h2>Publishing activity</h2>
                  <p>Verified submissions over the last 14 days (IST)</p>
                </div>
                <div className="chart-legend" aria-label="Chart channels">
                  <span className="legend-item">
                    <span className="swatch swatch-linkedin" aria-hidden="true" />
                    LinkedIn
                  </span>
                  <span className="legend-item">
                    <span className="swatch swatch-instagram" aria-hidden="true" />
                    Instagram
                  </span>
                </div>
              </div>

              <div className="chart-readout">
                <span className="chart-readout-date">
                  {activeDay.fullLabel} IST
                </span>
                <span className="chart-readout-metrics">
                  LinkedIn {activeDay.linkedin} · Instagram {activeDay.instagram}
                </span>
              </div>

              <div className="chart-body">
                <div className="chart-y-axis" aria-hidden="true">
                  {activitySeries.yTicks.map((tick) => (
                    <span key={tick}>{tick}</span>
                  ))}
                </div>
                <div className="chart-plot-wrap">
                  <div className="chart-gridlines" aria-hidden="true">
                    {activitySeries.yTicks.map((tick) => (
                      <div className="chart-gridline" key={tick} />
                    ))}
                  </div>
                  <div className="chart-bars">
                    {activitySeries.days.map((day) => {
                      const liPct =
                        day.linkedin > 0
                          ? Math.max(
                              8,
                              Math.round(
                                (day.linkedin / activitySeries.niceMax) * 100,
                              ),
                            )
                          : 0;
                      const igPct =
                        day.instagram > 0
                          ? Math.max(
                              8,
                              Math.round(
                                (day.instagram / activitySeries.niceMax) * 100,
                              ),
                            )
                          : 0;
                      const isActive = activeDay.key === day.key;

                      return (
                        <button
                          key={day.key}
                          type="button"
                          className={`bar-slot ${isActive ? "active" : ""}`}
                          onMouseEnter={() => setHoveredDayKey(day.key)}
                          onFocus={() => setHoveredDayKey(day.key)}
                          onClick={() =>
                            setSelectedDate(
                              selectedDate === day.key ? "" : day.key,
                            )
                          }
                          title={`${day.fullLabel} IST: LinkedIn ${day.linkedin}, Instagram ${day.instagram}`}
                        >
                          <div className="bar-slot-area">
                            {day.total > 0 && (
                              <span className="bar-count">{day.total}</span>
                            )}
                            <div className="bar-pair">
                              <span
                                className={`bar-col ${day.linkedin > 0 ? "linkedin" : "empty"}`}
                                style={
                                  day.linkedin > 0
                                    ? { height: `${liPct}%` }
                                    : undefined
                                }
                              />
                              <span
                                className={`bar-col ${day.instagram > 0 ? "instagram" : "empty"}`}
                                style={
                                  day.instagram > 0
                                    ? { height: `${igPct}%` }
                                    : undefined
                                }
                              />
                            </div>
                          </div>
                          <span className="bar-label">{day.dayNumber}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              <div className="panel-footer">
                <span>Click any bar or calendar date to filter publishing history</span>
                <span className="mono">
                  14d total:{" "}
                  {activitySeries.days.reduce((sum, d) => sum + d.total, 0)}
                </span>
              </div>
            </article>

            <div className="side-moments">
              <article className="panel">
                <div className="panel-heading">
                  <div>
                    <h2>Dispatch calendar</h2>
                    <p>{calendar.label}</p>
                  </div>
                  <div className="calendar-header-actions">
                    {selectedDate && (
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => setSelectedDate("")}
                      >
                        <X size={16} strokeWidth={1.5} aria-hidden="true" />
                        <span>Clear</span>
                      </button>
                    )}
                  </div>
                </div>

                <div className="calendar-grid">
                  {["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"].map((day) => (
                    <div className="calendar-weekday" key={day}>
                      {day}
                    </div>
                  ))}
                  {calendar.cells.map((cell, index) => (
                    <button
                      key={index}
                      type="button"
                      className={[
                        "calendar-day",
                        !cell.day ? "blank" : "",
                        selectedDate === cell.date ? "selected" : "",
                        calendar.today === cell.date ? "today" : "",
                      ]
                        .filter(Boolean)
                        .join(" ")}
                      disabled={!cell.day}
                      onClick={() =>
                        setSelectedDate(
                          selectedDate === cell.date ? "" : cell.date,
                        )
                      }
                      title={
                        cell.date
                          ? `${cell.date}: ${cell.count} tracked outcomes`
                          : ""
                      }
                    >
                      <span>{cell.day || ""}</span>
                      {cell.count > 0 && (
                        <span
                          className="calendar-outcome-dot"
                          aria-label={`${cell.count} outcomes`}
                        />
                      )}
                    </button>
                  ))}
                </div>

                <div className="panel-footer">
                  <span>
                    {selectedDate
                      ? `Filtering by ${selectedDate}`
                      : "Dots mark days with ledger outcomes"}
                  </span>
                </div>
              </article>

              <article className="panel">
                <div className="panel-heading">
                  <div>
                    <h2>Platform delivery</h2>
                    <p>Ledger outcomes by channel</p>
                  </div>
                </div>

                <div className="platform-list">
                  {(["linkedin", "instagram"] as const).map((name) => {
                    const counts = data?.counts[name];
                    const total = counts
                      ? Object.values(counts).reduce((a, b) => a + b, 0)
                      : 0;
                    const good =
                      (counts?.submitted || 0) + (counts?.succeeded || 0);
                    const pct = total ? Math.round((good / total) * 100) : 0;
                    const Icon = name === "linkedin" ? Send : Share2;

                    return (
                      <div className="platform-row" key={name}>
                        <div className="platform-row-top">
                          <span className="platform-name">
                            <Icon size={16} strokeWidth={1.5} aria-hidden="true" />
                            <span>
                              {name === "linkedin" ? "LinkedIn" : "Instagram"}
                            </span>
                          </span>
                          <span className="platform-ratio">
                            {good} <span>/ {total}</span>
                          </span>
                        </div>
                        <div className="progress-track">
                          <span
                            className="progress-fill"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <div className="platform-sub">
                          <span>{pct}% submitted or verified</span>
                          <span>{counts?.failed || 0} failed</span>
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="panel-footer">
                  <span>
                    Submitted means the publishing API returned an ID
                  </span>
                </div>
              </article>
            </div>
          </section>

          <section className="panel" id="content">
            <div className="panel-heading">
              <div>
                <h2>Recent content</h2>
                <p>Click any topic to inspect copy, slides, and cited sources</p>
              </div>
              <span className="meta-count">
                {data?.content.length ?? 0} topics
              </span>
            </div>

            <div className="content-list">
              {(data?.content || []).slice(0, 8).map((item) => (
                <button
                  type="button"
                  className="content-row content-row-interactive"
                  key={item.key}
                  onClick={() => setSelectedContentKey(item.key)}
                >
                  <div className="content-date-box">
                    {fmtIST(item.generatedAt, false)}
                  </div>
                  <div className="content-main">
                    <span className="content-title">{item.topic}</span>
                    <span className="content-meta">
                      {formatPillar(item.contentPillar)} ·{" "}
                      <span className="mono">{fmtIST(item.generatedAt)}</span>
                    </span>
                  </div>
                  <div className="content-states">
                    <span className="channel-pill">
                      <span>LinkedIn</span>
                      <StatusTag value={item.platforms.linkedin?.status} />
                    </span>
                    <span className="channel-pill">
                      <span>Instagram</span>
                      <StatusTag value={item.platforms.instagram?.status} />
                    </span>
                    <span className="inspect-cue" aria-hidden="true">
                      <Eye size={14} strokeWidth={1.5} />
                    </span>
                  </div>
                </button>
              ))}
              {!loading && !data?.content.length && (
                <div className="empty-state">
                  No content records found in the repository
                </div>
              )}
            </div>

            <div className="panel-footer">
              <span>
                Select a topic to open archived slide previews, post copy, and source links
              </span>
              <a className="inline-link" href="#publishing">
                <span>View publishing history</span>
                <ArrowUpRight size={16} strokeWidth={1.5} aria-hidden="true" />
              </a>
            </div>
          </section>

          <section className="panel" id="publishing">
            <div className="panel-heading">
              <div>
                <h2>Publishing history</h2>
                <p>
                  Search and filter platform delivery attempts by date and status
                </p>
              </div>
              <span className="meta-count">
                {filteredActivity.length} records
              </span>
            </div>

            <div className="filters">
              <div className="search-field">
                <Search size={16} strokeWidth={1.5} aria-hidden="true" />
                <input
                  aria-label="Search topic"
                  placeholder="Search topics"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </div>
              <select
                className="filter-control"
                aria-label="Filter platform"
                value={platform}
                onChange={(e) => setPlatform(e.target.value)}
              >
                <option value="all">All platforms</option>
                <option value="linkedin">LinkedIn</option>
                <option value="instagram">Instagram</option>
              </select>
              <select
                className="filter-control"
                aria-label="Filter status"
                value={status}
                onChange={(e) => setStatus(e.target.value)}
              >
                <option value="all">All statuses</option>
                {[
                  "submitted",
                  "succeeded",
                  "failed",
                  "unknown",
                  "in_progress",
                  "pending",
                ].map((s) => (
                  <option key={s} value={s}>
                    {statusLabel(s)}
                  </option>
                ))}
              </select>
              <input
                className="filter-control mono"
                aria-label="Filter date"
                type="date"
                value={selectedDate}
                onChange={(e) => setSelectedDate(e.target.value)}
              />
              <button
                type="button"
                className="clear-button"
                onClick={() => {
                  setQuery("");
                  setPlatform("all");
                  setStatus("all");
                  setSelectedDate("");
                }}
              >
                Clear
              </button>
            </div>

            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Topic</th>
                    <th>Platform</th>
                    <th>Status</th>
                    <th>Last updated</th>
                    <th className="num">Attempts</th>
                    <th>Post</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredActivity.map((item) => (
                    <tr key={item.id}>
                      <td className="topic-cell">
                        <button
                          type="button"
                          className="topic-inspect-button"
                          onClick={() => setSelectedContentKey(item.contentKey)}
                        >
                          <span className="topic-title">{item.topic}</span>
                        </button>
                        {item.error && (
                          <span className="error-text" title={item.error}>
                            {item.error}
                          </span>
                        )}
                      </td>
                      <td className="platform-cell">
                        {item.platform === "linkedin"
                          ? "LinkedIn"
                          : "Instagram"}
                      </td>
                      <td>
                        <StatusTag value={item.status} />
                      </td>
                      <td className="mono">{fmtIST(item.updatedAt)}</td>
                      <td className="num mono">{item.attempts}</td>
                      <td>
                        <div className="row-actions">
                          {item.permalink ? (
                            <a
                              className="inline-link"
                              href={item.permalink}
                              target="_blank"
                              rel="noreferrer"
                            >
                              <span>Open</span>
                              <ArrowUpRight
                                size={16}
                                strokeWidth={1.5}
                                aria-hidden="true"
                              />
                            </a>
                          ) : item.externalId ? (
                            <span className="muted-id" title={item.externalId}>
                              ID saved
                            </span>
                          ) : (
                            "—"
                          )}
                          <button
                            type="button"
                            className="inline-inspect-btn"
                            onClick={() => setSelectedContentKey(item.contentKey)}
                            aria-label={`Inspect ${item.topic}`}
                          >
                            <Eye size={14} strokeWidth={1.5} aria-hidden="true" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                  {!loading && filteredActivity.length === 0 && (
                    <tr>
                      <td colSpan={6} className="empty-state">
                        No matching publishing records
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            <div className="panel-footer">
              <span>Timestamps shown in Asia/Kolkata (IST)</span>
              <span className="mono">Up to 60 recent attempts</span>
            </div>
          </section>

          <section className="panel" id="workflows">
            <div className="panel-heading">
              <div>
                <h2>Workflow runs</h2>
                <p>Recent GitHub Actions executions</p>
              </div>
              <a
                className="inline-link"
                href={`https://github.com/${repoPath}/actions`}
                target="_blank"
                rel="noreferrer"
              >
                <span>Open Actions</span>
                <ArrowUpRight size={16} strokeWidth={1.5} aria-hidden="true" />
              </a>
            </div>

            <div className="workflow-list">
              {(data?.workflows || []).slice(0, 8).map((run) => {
                const outcome =
                  run.status === "in_progress" || run.status === "queued"
                    ? run.status
                    : run.conclusion || "unknown";
                const iconClass =
                  run.conclusion === "success"
                    ? "workflow-icon success"
                    : run.conclusion === "failure"
                      ? "workflow-icon failure"
                      : "workflow-icon";

                return (
                  <div className="workflow-row" key={run.id}>
                    <div className={iconClass}>
                      {run.conclusion === "success" ? (
                        <Check size={16} strokeWidth={1.5} aria-hidden="true" />
                      ) : run.conclusion === "failure" ? (
                        <AlertCircle
                          size={16}
                          strokeWidth={1.5}
                          aria-hidden="true"
                        />
                      ) : (
                        <Clock size={16} strokeWidth={1.5} aria-hidden="true" />
                      )}
                    </div>
                    <div className="workflow-main">
                      <span className="workflow-title">{run.name}</span>
                      <span className="workflow-meta">
                        #{run.runNumber} · {run.event.replaceAll("_", " ")} ·{" "}
                        {run.branch}
                      </span>
                    </div>
                    <StatusTag value={outcome} />
                    <time className="workflow-time">
                      {fmtIST(run.createdAt)}
                    </time>
                    <a
                      className="inline-link"
                      href={run.url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <span>Logs</span>
                      <ArrowUpRight
                        size={16}
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                    </a>
                  </div>
                );
              })}

              {!loading && !data?.workflows.length && (
                <div className="empty-state">
                  {data?.system.workflowsNote || "No workflow runs found"}
                </div>
              )}
            </div>
          </section>

          <section className="panel" id="health">
            <div className="panel-heading">
              <div>
                <h2>System health</h2>
                <p>Data sources, schedule cadence, and archive coverage</p>
              </div>
            </div>

            <div className="health-grid">
              <div className="health-item">
                <div className="health-item-left">
                  <GitBranch
                    className="health-icon"
                    size={16}
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                  <div className="health-item-text">
                    <strong>GitHub API</strong>
                    <span>
                      {data?.system.workflowsNote ||
                        `Ledger loaded from ${data?.stateBranch || "publishing-state"} and Actions API is reachable`}
                    </span>
                  </div>
                </div>
                <StatusTag value={data?.system.github || "unknown"} />
              </div>

              <div className="health-item">
                <div className="health-item-left">
                  <Clock
                    className="health-icon"
                    size={16}
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                  <div className="health-item-text">
                    <strong>Latest workflow</strong>
                    <span className="mono">
                      {latestRun
                        ? `${latestRun.name} · ${fmtIST(latestRun.createdAt)}`
                        : "Unavailable without Actions API"}
                    </span>
                  </div>
                </div>
                <StatusTag
                  value={latestRun?.conclusion || latestRun?.status || "unknown"}
                />
              </div>

              <div className="health-item">
                <div className="health-item-left">
                  <CalendarDays
                    className="health-icon"
                    size={16}
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                  <div className="health-item-text">
                    <strong>Schedule cadence</strong>
                    <span>
                      {data?.system.scheduleCadence.message ||
                        "Checking Sun · Tue · Thu cadence"}
                    </span>
                  </div>
                </div>
                <StatusTag
                  value={data?.system.scheduleCadence.status || "pending"}
                />
              </div>

              <div className="health-item">
                <div className="health-item-left">
                  <Archive
                    className="health-icon"
                    size={16}
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                  <div className="health-item-text">
                    <strong>Post archive</strong>
                    <span>
                      {data?.system.contentArchive.message ||
                        "Checking availability"}
                    </span>
                  </div>
                </div>
                <StatusTag
                  value={
                    data?.system.contentArchive.fullCopyAvailable
                      ? "available"
                      : "connected"
                  }
                />
              </div>
            </div>

            <div className="panel-footer">
              <span className="mono">
                Ledger updated: {fmtIST(data?.ledgerUpdatedAt)}
              </span>
              <span className="mono">
                Checked: {fmtIST(data?.checkedAt)}
              </span>
            </div>
          </section>

          <footer className="footer">
            <span>SocialOps Dashboard</span>
            <span>Read-only monitor · GitHub Pages static build</span>
          </footer>
        </div>
      </section>

      <PostInspectorDrawer
        item={selectedContent}
        onClose={() => setSelectedContentKey(null)}
      />
    </main>
  );
}
