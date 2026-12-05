"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

type PlatformState = {
  status?: string;
  attempts?: number;
  updated_at?: string;
  finished_at?: string;
  external_id?: string | null;
  permalink?: string | null;
  error?: string | null;
  verification?: string;
};

type ContentItem = {
  key: string;
  topic: string;
  generatedAt: string;
  contentPillar?: string;
  platforms: Record<string, PlatformState>;
};

type ActivityItem = {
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

type DashboardData = {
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
  workflows: Array<{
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
  }>;
  system: {
    github: string;
    latestRun: { name: string; status: string; conclusion: string | null; createdAt: string; url: string } | null;
    researchReport: { available: boolean; message: string };
    contentArchive: { fullCopyAvailable: boolean; message: string };
  };
  error?: string;
};

const fmt = (value?: string | null, withTime = true) => {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    day: "2-digit", month: "short", year: "numeric",
    ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}),
    timeZone: "Asia/Kolkata",
  }).format(date);
};

const shortDate = (value?: string | null) => fmt(value, false);
const dateKey = (value?: string | null) => value ? new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(value)) : "";
const titleCase = (value?: string) => (value || "unknown").replaceAll("_", " ").replace(/\b\w/g, (m) => m.toUpperCase());

function Status({ value }: { value?: string }) {
  const status = (value || "unknown").toLowerCase();
  return <span className={`status status-${status}`}><i />{titleCase(status)}</span>;
}

function Metric({ label, value, detail, tone = "default" }: { label: string; value: number | string; detail: string; tone?: string }) {
  return <article className="metric-card">
    <div className="metric-top"><span>{label}</span><span className={`metric-dot ${tone}`} /></div>
    <strong>{value}</strong>
    <small>{detail}</small>
  </article>;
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

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const response = await fetch("/api/dashboard", { cache: "no-store" });
      const json = await response.json();
      if (!response.ok) throw new Error(json.error || "Dashboard data could not be loaded.");
      setData(json);
      setError("");
      setLastRefresh(new Date().toISOString());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unexpected dashboard error.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const filteredActivity = useMemo(() => (data?.activity || []).filter((item) => {
    const matchesQuery = !query || item.topic.toLowerCase().includes(query.toLowerCase());
    const matchesPlatform = platform === "all" || item.platform === platform;
    const matchesStatus = status === "all" || item.status === status;
    const matchesDate = !selectedDate || dateKey(item.updatedAt || item.generatedAt) === selectedDate;
    return matchesQuery && matchesPlatform && matchesStatus && matchesDate;
  }), [data, query, platform, status, selectedDate]);

  const publishedCount = (data?.activity || []).filter((item) => ["submitted", "succeeded"].includes(item.status)).length;
  const failedCount = (data?.activity || []).filter((item) => ["failed", "unknown"].includes(item.status)).length;
  const activeCount = (data?.workflows || []).filter((run) => run.status === "in_progress" || run.status === "queued").length;
  const latestRun = data?.system.latestRun;
  const calendar = useMemo(() => {
    const now = new Date();
    const parts = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Kolkata", year: "numeric", month: "numeric", day: "numeric" }).formatToParts(now);
    const part = (type: string) => Number(parts.find((item) => item.type === type)?.value || 0);
    const year = part("year");
    const month = part("month") - 1;
    const today = part("day");
    const first = new Date(Date.UTC(year, month, 1));
    const offset = first.getUTCDay();
    const daysInMonth = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    const cells = Array.from({ length: Math.ceil((offset + daysInMonth) / 7) * 7 }, (_, index) => {
      const day = index - offset + 1;
      if (day < 1 || day > daysInMonth) return { day: null as number | null, date: "", count: 0 };
      const date = String(year) + "-" + String(month + 1).padStart(2, "0") + "-" + String(day).padStart(2, "0");
      const count = (data?.activity || []).filter((item) => dateKey(item.updatedAt || item.generatedAt) === date && ["submitted", "succeeded", "failed", "unknown"].includes(item.status)).length;
      return { day, date, count };
    });
    return { label: new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric", timeZone: "Asia/Kolkata" }).format(now), today: String(year) + "-" + String(month + 1).padStart(2, "0") + "-" + String(today).padStart(2, "0"), cells };
  }, [data]);

  const dailyBars = useMemo(() => {
    const days = Array.from({ length: 7 }, (_, index) => {
      const date = new Date();
      date.setDate(date.getDate() - (6 - index));
      const key = date.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
      const count = (data?.activity || []).filter((item) => (item.updatedAt || "").slice(0, 10) === key && ["submitted", "succeeded"].includes(item.status)).length;
      return { label: new Intl.DateTimeFormat("en", { weekday: "short", timeZone: "Asia/Kolkata" }).format(date), count };
    });
    const max = Math.max(1, ...days.map((day) => day.count));
    return days.map((day) => ({ ...day, height: Math.max(5, (day.count / max) * 100) }));
  }, [data]);

  return <main className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark">S</div><div><b>social<span>ops</span></b><small>AUTOMATION CLOUD</small></div></div>
      <div className="workspace-label">WORKSPACE</div>
      <nav>
        <a className="nav-link active" href="#overview"><span>◫</span> Overview</a>
        <a className="nav-link" href="#content"><span>▤</span> Content library</a>
        <a className="nav-link" href="#publishing"><span>◷</span> Publishing history</a>
        <a className="nav-link" href="#workflows"><span>⌘</span> Workflow runs</a>
        <a className="nav-link" href="#health"><span>⌁</span> System health</a>
      </nav>
      <div className="sidebar-bottom">
        <div className="connection"><span className="live-dot" /> GitHub connected</div>
        <div className="repo-name">jayarajt150-creator/<br />social-media-automation-cloud</div>
        <a className="github-link" href={`https://github.com/${data?.repository || "jayarajt150-creator/social-media-automation-cloud"}`} target="_blank" rel="noreferrer">Open repository ↗</a>
      </div>
    </aside>

    <section className="main-panel">
      <header className="topbar">
        <div className="breadcrumb">Workspace <span>/</span> Overview</div>
        <div className="top-actions">
          <span className="updated-label">{lastRefresh ? `Updated ${fmt(lastRefresh)} IST` : "Waiting for data"}</span>
          <button className="refresh-button" onClick={() => void refresh()} disabled={loading}>{loading ? "Refreshing…" : "↻ Refresh data"}</button>
          <div className="avatar">JT</div>
        </div>
      </header>

      <div className="page-content">
        <section className="welcome-row" id="overview">
          <div><div className="eyebrow">SOCIAL MEDIA AUTOMATION</div><h1>Good to see you.</h1><p>Your publishing operations, content pipeline, and workflow health in one place.</p></div>
          <div className="date-chip">◷ &nbsp; India Standard Time <b>IST · UTC+5:30</b></div>
        </section>

        {error && <div className="error-banner"><b>Could not refresh dashboard</b><span>{error}</span><button onClick={() => void refresh()}>Retry</button></div>}

        <section className="metrics-grid">
          <Metric label="CONTENT ITEMS" value={data?.counts.contentItems ?? "—"} detail="Topics in history and ledger" />
          <Metric label="PUBLISH ATTEMPTS" value={publishedCount} detail="Submitted or verified platform posts" tone="green" />
          <Metric label="NEEDS ATTENTION" value={failedCount} detail="Failed or uncertain outcomes" tone="red" />
          <Metric label="ACTIVE WORKFLOWS" value={activeCount} detail="Queued or currently running" tone="blue" />
        </section>

        <section className="panel calendar-panel" id="calendar">
          <div className="panel-heading"><div><h2>Publishing calendar</h2><p>Choose a day to inspect publishing outcomes recorded on that date</p></div><span className="range-pill">{calendar.label.toUpperCase()}</span></div>
          <div className="calendar-grid">
            {["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"].map((day) => <div className="calendar-weekday" key={day}>{day}</div>)}
            {calendar.cells.map((cell, index) => <button key={index} className={"calendar-day " + (!cell.day ? "blank " : "") + (selectedDate === cell.date ? "selected " : "") + (calendar.today === cell.date ? "today" : "")} disabled={!cell.day} onClick={() => setSelectedDate(selectedDate === cell.date ? "" : cell.date)} title={cell.date ? cell.date + ": " + cell.count + " tracked publishing outcomes" : ""}>
              <span>{cell.day || ""}</span>{cell.count > 0 && <i>{cell.count}</i>}
            </button>)}
          </div>
          <div className="calendar-legend"><span><i className="calendar-dot" /> Days with publishing outcomes</span><span>{selectedDate ? "Filtering: " + selectedDate : "Select a date to filter the history below"}</span></div>
        </section>

        <section className="overview-grid">
          <article className="panel chart-panel">
            <div className="panel-heading"><div><h2>Publishing activity</h2><p>Successful submissions over the last 7 days</p></div><span className="range-pill">LAST 7 DAYS</span></div>
            <div className="chart-area">
              <div className="chart-y"><span>More</span><span>Activity</span><span>Less</span></div>
              <div className="bar-chart">{dailyBars.map((bar) => <div className="bar-column" key={bar.label}><div className="bar-track"><div className="bar-fill" style={{ height: `${bar.height}%` }} /></div><small>{bar.label}</small></div>)}</div>
            </div>
            <div className="chart-foot"><span><i className="legend-dot" /> Published / submitted</span><span>Based on publishing ledger timestamps</span></div>
          </article>

          <article className="panel platform-panel">
            <div className="panel-heading"><div><h2>Platform status</h2><p>Latest ledger state by channel</p></div><span className="live-pill"><i /> LIVE DATA</span></div>
            {(["linkedin", "instagram"] as const).map((name) => {
              const c = data?.counts[name];
              const total = c ? Object.values(c).reduce((a, b) => a + b, 0) : 0;
              const good = (c?.submitted || 0) + (c?.succeeded || 0);
              return <div className="platform-row" key={name}><div className={`platform-icon ${name}`}>{name === "linkedin" ? "in" : "◎"}</div><div className="platform-info"><b>{name === "linkedin" ? "LinkedIn" : "Instagram"}</b><small>{good} submitted / verified of {total} tracked</small><div className="progress"><span style={{ width: total ? `${(good / total) * 100}%` : "0%" }} /></div></div><b className="platform-number">{good}<small> / {total}</small></b></div>;
            })}
            <div className="platform-note">Submitted means the publishing provider returned an ID. It is not independent proof that the post is live.</div>
          </article>
        </section>

        <section className="panel content-panel" id="content">
          <div className="panel-heading"><div><h2>Recent content</h2><p>Topics generated by your content pipeline</p></div><span className="count-pill">{data?.content.length ?? 0} ITEMS</span></div>
          <div className="content-list">
            {(data?.content || []).slice(0, 6).map((item) => <div className="content-item" key={item.key}>
              <div className="content-date"><b>{item.generatedAt ? new Date(item.generatedAt).toLocaleDateString("en-IN", { day: "2-digit", timeZone: "Asia/Kolkata" }) : "—"}</b><small>{item.generatedAt ? new Date(item.generatedAt).toLocaleDateString("en-IN", { month: "short", timeZone: "Asia/Kolkata" }) : ""}</small></div>
              <div className="content-main"><b>{item.topic}</b><small>{item.contentPillar || "Content topic"} · Generated {fmt(item.generatedAt)}</small></div>
              <div className="content-states"><span>IN <Status value={item.platforms.linkedin?.status} /></span><span>IG <Status value={item.platforms.instagram?.status} /></span></div>
            </div>)}
            {!loading && !data?.content.length && <div className="empty-state">No content records found in the repository yet.</div>}
          </div>
          <div className="panel-footer"><span>Topic history is durable; full post copy is not currently committed.</span><a href="#publishing">View publishing records →</a></div>
        </section>

        <section className="panel history-panel" id="publishing">
          <div className="panel-heading"><div><h2>Publishing history</h2><p>Filter individual platform attempts by date, status, and topic</p></div><span className="count-pill">{filteredActivity.length} RECORDS</span></div>
          <div className="filters">
            <input aria-label="Search topic" placeholder="⌕  Search topics…" value={query} onChange={(e) => setQuery(e.target.value)} />
            <select aria-label="Filter platform" value={platform} onChange={(e) => setPlatform(e.target.value)}><option value="all">All platforms</option><option value="linkedin">LinkedIn</option><option value="instagram">Instagram</option></select>
            <select aria-label="Filter status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="all">All statuses</option>{["submitted","succeeded","failed","unknown","in_progress","pending"].map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}</select>
            <input aria-label="Filter date" type="date" value={selectedDate} onChange={(e) => setSelectedDate(e.target.value)} />
            <button className="clear-button" onClick={() => { setQuery(""); setPlatform("all"); setStatus("all"); setSelectedDate(""); }}>Clear</button>
          </div>
          <div className="table-wrap"><table><thead><tr><th>CONTENT / TOPIC</th><th>PLATFORM</th><th>STATUS</th><th>LAST UPDATED</th><th>ATTEMPTS</th><th>POST</th></tr></thead><tbody>
            {filteredActivity.map((item) => <tr key={item.id}><td className="topic-cell"><b>{item.topic}</b>{item.error && <small className="error-text" title={item.error}>{item.error}</small>}</td><td><span className={`platform-label ${item.platform}`}>{item.platform === "linkedin" ? "in LinkedIn" : "◎ Instagram"}</span></td><td><Status value={item.status} /></td><td>{fmt(item.updatedAt)}</td><td>{item.attempts}</td><td>{item.permalink ? <a className="post-link" href={item.permalink} target="_blank" rel="noreferrer">Open ↗</a> : item.externalId ? <span className="muted-id" title={item.externalId}>ID saved</span> : "—"}</td></tr>)}
            {!loading && filteredActivity.length === 0 && <tr><td colSpan={6} className="empty-state">No matching publishing records.</td></tr>}
          </tbody></table></div>
          <div className="panel-footer"><span>All timestamps are displayed in Asia/Kolkata (IST).</span><span>Showing up to 60 recent attempts</span></div>
        </section>

        <section className="panel workflows-panel" id="workflows">
          <div className="panel-heading"><div><h2>Workflow runs</h2><p>Recent GitHub Actions executions</p></div><a className="subtle-link" href={`https://github.com/${data?.repository || "jayarajt150-creator/social-media-automation-cloud"}/actions`} target="_blank" rel="noreferrer">Open Actions ↗</a></div>
          <div className="workflow-list">
            {(data?.workflows || []).slice(0, 8).map((run) => <div className="workflow-row" key={run.id}><div className={`workflow-icon ${run.conclusion === "success" ? "success" : run.conclusion === "failure" ? "failure" : ""}`}>{run.conclusion === "success" ? "✓" : run.conclusion === "failure" ? "!" : "↻"}</div><div className="workflow-main"><b>{run.name}</b><small>#{run.runNumber} · {run.event.replaceAll("_", " ")} · {run.branch}</small></div><Status value={run.status === "in_progress" || run.status === "queued" ? run.status : run.conclusion || "unknown"} /><time>{fmt(run.createdAt)}</time><a href={run.url} target="_blank" rel="noreferrer">Details ↗</a></div>)}
            {!loading && !data?.workflows.length && <div className="empty-state">No workflow runs found.</div>}
          </div>
        </section>

        <section className="panel health-panel" id="health">
          <div className="panel-heading"><div><h2>System health</h2><p>Data availability and integration visibility</p></div><span className="count-pill">READ-ONLY MONITORING</span></div>
          <div className="health-grid">
            <div className="health-item"><span className="health-icon green">⌘</span><div><b>GitHub API</b><small>Repository data is reachable</small></div><Status value={data?.system.github || "unknown"} /></div>
            <div className="health-item"><span className="health-icon blue">◷</span><div><b>Latest workflow</b><small>{latestRun ? `${latestRun.name} · ${fmt(latestRun.createdAt)}` : "No workflow run found"}</small></div><Status value={latestRun?.conclusion || latestRun?.status || "unknown"} /></div>
            <div className="health-item"><span className="health-icon amber">⌕</span><div><b>Research report archive</b><small>{data?.system.researchReport.message || "Checking availability…"}</small></div><Status value={data?.system.researchReport.available ? "available" : "not_configured"} /></div>
            <div className="health-item"><span className="health-icon purple">▤</span><div><b>Full content archive</b><small>{data?.system.contentArchive.message || "Checking availability…"}</small></div><Status value={data?.system.contentArchive.fullCopyAvailable ? "available" : "limited"} /></div>
          </div>
          <div className="health-foot">Ledger last updated: {fmt(data?.ledgerUpdatedAt)} · Dashboard checked: {fmt(data?.checkedAt)}</div>
        </section>

        <footer className="footer"><span>SocialOps Dashboard <b>v1.0</b></span><span>Read-only view · No publishing controls connected</span></footer>
      </div>
    </section>
  </main>;
}
