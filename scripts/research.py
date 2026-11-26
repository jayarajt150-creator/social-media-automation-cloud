"""Daily trend research pipeline.

Collects public RSS/search results, asks Gemini to rank and summarize them,
and stores a dated research cache plus a 90-day topic history. It never publishes.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
REPORTS = DATA_DIR / "reports.md"
CACHE = DATA_DIR / "research.json"
HISTORY = DATA_DIR / "history.json"
USER_AGENT = "Mozilla/5.0 (compatible; TrendResearchBot/1.0)"
MAX_ITEMS = 30
LANES = [
    ("Digital marketing and SEO", "digital marketing SEO search engine optimization Google Ads conversion rate marketing analytics"),
    ("AI tools and automation", "AI tools automation agents productivity workflows business marketing"),
    ("Social media marketing", "Instagram LinkedIn TikTok social media algorithm creator marketing trends"),
    ("Business growth and entrepreneurship", "small business growth entrepreneurship startup sales customer acquisition business strategy"),
    ("Personal branding and marketing insights", "personal branding thought leadership LinkedIn creator economy marketing insights"),
]


def http_get(url: str, headers: dict | None = None, timeout: int = 20) -> bytes:
    request_headers = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/json, text/xml"}
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def parse_rss(xml_bytes: bytes, source: str, lane: str) -> list[dict]:
    items = []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return items
    for node in root.findall(".//item")[:15]:
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        desc = re.sub(r"<[^>]+>", " ", node.findtext("description") or "")
        desc = re.sub(r"\s+", " ", desc).strip()
        if title and link:
            items.append({"title": title[:300], "url": link, "snippet": desc[:700], "source": source, "lane": lane})
    # Atom fallback
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for node in root.findall(".//a:entry", ns)[:15]:
        title = (node.findtext("a:title", default="", namespaces=ns) or "").strip()
        link_node = node.find("a:link", ns)
        link = link_node.attrib.get("href", "") if link_node is not None else ""
        summary = node.findtext("a:summary", default="", namespaces=ns) or ""
        if title and link:
            items.append({"title": title[:300], "url": link, "snippet": summary[:700], "source": source, "lane": lane})
    return items


def collect_lane(lane: str, query: str) -> list[dict]:
    results = []
    encoded = urllib.parse.quote(query)
    feeds = [
        (f"https://www.reddit.com/search.rss?q={encoded}&sort=new&t=week", "Reddit"),
        (f"https://news.google.com/rss/search?q={encoded}+when%3A7d&hl=en-IN&gl=IN&ceid=IN%3Aen", "Google News"),
    ]
    for url, source in feeds:
        try:
            results.extend(parse_rss(http_get(url), source, lane))
        except Exception as exc:
            print(f"Source warning ({source}, {lane}): {type(exc).__name__}: {exc}")
    # Hacker News Algolia search is public and does not require an API key.
    try:
        hn_url = "https://hn.algolia.com/api/v1/search_by_date?" + urllib.parse.urlencode(
            {"query": query, "tags": "story", "numericFilters": "created_at_i>" + str(int(time.time()) - 7 * 86400), "hitsPerPage": 10}
        )
        payload = json.loads(http_get(hn_url))
        for hit in payload.get("hits", []):
            title = (hit.get("title") or hit.get("story_title") or "").strip()
            url = hit.get("url") or hit.get("story_url") or ""
            if title and url:
                results.append({"title": title[:300], "url": url, "snippet": (hit.get("story_text") or "")[:700], "source": "Hacker News", "lane": lane})
    except Exception as exc:
        print(f"Source warning (Hacker News, {lane}): {type(exc).__name__}: {exc}")
    return results


def load_history() -> list[dict]:
    if not HISTORY.exists():
        return []
    try:
        data = json.loads(HISTORY.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise RuntimeError("Research history is unreadable; refusing to overwrite it.") from exc
    if not isinstance(data, list):
        raise RuntimeError("Research history must be a JSON array; refusing to overwrite it.")
    cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).date().isoformat()
    return [item for item in data if isinstance(item, dict) and item.get("date", "") >= cutoff]


def validate_topics(analysis: dict) -> list[dict]:
    """Require at least one usable topic before replacing the last good cache."""
    if not isinstance(analysis, dict):
        raise RuntimeError("Gemini research response must be a JSON object.")
    topics = analysis.get("topics")
    if not isinstance(topics, list) or not topics:
        raise RuntimeError("Gemini returned no topics; previous successful research has been preserved.")
    selected = topics[:3]
    for index, topic in enumerate(selected, start=1):
        if not isinstance(topic, dict):
            raise RuntimeError(f"Gemini topic {index} is not a JSON object.")
        title = topic.get("title")
        if not isinstance(title, str) or not title.strip():
            raise RuntimeError(f"Gemini topic {index} has no valid title.")
    return selected


def atomic_write_texts(updates: list[tuple[Path, str]]) -> None:
    """Stage every output first, then atomically replace each target file."""
    staged: list[tuple[str, Path]] = []
    try:
        for target, content in updates:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(
                prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
            )
            staged.append((temporary, target))
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())

        # The caller supplies research.json last so it remains the success marker.
        for temporary, target in staged:
            os.replace(temporary, target)
    finally:
        for temporary, _target in staged:
            try:
                Path(temporary).unlink(missing_ok=True)
            except OSError:
                pass



class GeminiHTTPError(RuntimeError):
    def __init__(self, status: int, detail: str):
        self.status = status
        super().__init__(f"Gemini API HTTP {status}: {detail}")


def gemini_research(api_key: str, model: str, candidates: list[dict], history: list[dict]) -> dict:
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model, safe='')}:generateContent"
    prompt = {
        "task": "Select and analyze the three strongest timely social content opportunities for a digital marketer, covering digital marketing and SEO; AI tools and automation; social media marketing; business growth and entrepreneurship; and personal branding and marketing insights.",
        "content_pillars": [lane for lane, _ in LANES],
        "rules": [
            "Use only the supplied candidate sources. Do not invent facts, statistics, quotes, dates, or URLs.",
            "Prioritize recency, evidence quality, audience relevance, practical value, and discussion potential.",
            "Use the supplied candidate lane to assign each topic to exactly one content_pillar from the provided list.",
            "Across the three selected topics, aim for variety across content pillars. When quality is comparable, avoid selecting multiple topics from the same pillar; never force a weak topic just to fill a category.",
            "Prefer timely topics with a strong human angle, useful business implications, and potential for an engaging or witty hook. Do not distort sources to make a topic funny.",
            "Avoid topics substantially similar to the recent topic history.",
            "Return no more than 3 topics. If evidence is weak, return fewer.",
            "For every topic include content_pillar, title, why_now, key_takeaways (2-4), suggested_angle, hook, caveats, and source_urls copied exactly from candidates.",
            "Return valid JSON only, matching {topics:[...]}.",
        ],
        "candidates": candidates[:MAX_ITEMS],
        "recent_topic_history": history[-90:],
    }
    body = {
        "contents": [{"role": "user", "parts": [{"text": json.dumps(prompt, ensure_ascii=False)}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3, "maxOutputTokens": 5000},
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    retryable_statuses = {408, 429, 500, 502, 503, 504}
    result = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                result = json.loads(response.read())
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1200]
            if exc.code not in retryable_statuses or attempt == 2:
                raise GeminiHTTPError(exc.code, detail) from exc
            delay = 2 ** (attempt + 1)
            print(f"Gemini {model} returned HTTP {exc.code}; retrying in {delay}s (attempt {attempt + 2}/3).")
            time.sleep(delay)
        except (TimeoutError, urllib.error.URLError) as exc:
            if attempt == 2:
                raise RuntimeError(f"Gemini {model} request timed out or failed: {exc}") from exc
            delay = 2 ** (attempt + 1)
            print(f"Gemini {model} network/timeout error; retrying in {delay}s (attempt {attempt + 2}/3).")
            time.sleep(delay)
    if result is None:
        raise RuntimeError(f"Gemini {model} failed without returning a response.")
    parts = result.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise RuntimeError("Gemini returned no text. Check model access and API quota.")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Gemini response was not valid JSON: {text[:500]}") from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("topics"), list):
        raise RuntimeError("Gemini response did not contain a valid topics array.")
    return parsed


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL")
    if not api_key or not model:
        print("Missing required GitHub Actions secrets: GEMINI_API_KEY and/or GEMINI_MODEL")
        return 1

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    history = load_history()
    all_candidates = []
    per_lane_limit = max(1, MAX_ITEMS // len(LANES))
    for lane, query in LANES:
        print(f"Collecting: {lane}")
        lane_candidates = collect_lane(lane, query)
        # Round-robin sources so one feed cannot dominate a content pillar.
        source_groups = {}
        for candidate in lane_candidates:
            source_groups.setdefault(candidate.get("source", "Unknown"), []).append(candidate)
        selected_lane_candidates = []
        while source_groups and len(selected_lane_candidates) < per_lane_limit:
            for source_name in list(source_groups):
                source_items = source_groups[source_name]
                if source_items:
                    selected_lane_candidates.append(source_items.pop(0))
                if len(selected_lane_candidates) >= per_lane_limit:
                    break
            source_groups = {name: items for name, items in source_groups.items() if items}
        # Reserve space for every preference so early lanes cannot dominate the prompt.
        all_candidates.extend(selected_lane_candidates)

    # Deduplicate by canonical URL and cap prompt size.
    unique = {}
    for item in all_candidates:
        unique.setdefault(item["url"].split("?")[0], item)
    candidates = list(unique.values())[:MAX_ITEMS]
    if not candidates:
        raise RuntimeError("No source results were collected. RSS/API sources may be temporarily unavailable.")

    print(f"Collected {len(candidates)} candidate links.")
    today = datetime.now(timezone.utc).date().isoformat()

    # Persist source collection before calling Gemini, so a temporary model outage
    # does not discard the research candidates.
    CACHE.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "date_utc": today,
        "status": "collected_pending_analysis",
        "model": model,
        "candidate_count": len(candidates),
        "topics": [],
        "sources": candidates,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
    models_to_try = [model]
    if fallback_model and fallback_model != model:
        models_to_try.append(fallback_model)

    analysis = None
    last_error = None
    for selected_model in models_to_try:
        print(f"Requesting Gemini analysis with {selected_model}.")
        try:
            analysis = gemini_research(api_key, selected_model, candidates, history)
            model = selected_model
            break
        except GeminiHTTPError as exc:
            last_error = exc
            if exc.status not in {408, 429, 500, 502, 503, 504}:
                raise
            print(f"Primary/fallback model {selected_model} remained unavailable after retries: {exc}")
        except (RuntimeError, TimeoutError, urllib.error.URLError) as exc:
            last_error = exc
            print(f"Model {selected_model} failed: {exc}")

    if analysis is None:
        raise RuntimeError(
            f"All configured Gemini models failed. Candidate links are saved in data/research.json. Last error: {last_error}"
        )

    topics = analysis["topics"][:3]
    cache = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "date_utc": today,
        "status": "complete",
        "model": model,
        "candidate_count": len(candidates),
        "topics": topics,
        "sources": candidates,
    }
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [f"# Daily Trend Research — {today}", "", f"Collected {len(candidates)} candidate links; selected {len(topics)} topics.", ""]
    for index, topic in enumerate(topics, 1):
        lines += [f"## {index}. {topic.get('title', 'Untitled topic')}", "", f"**Content pillar:** {topic.get('content_pillar', 'Unspecified')}", "", f"**Why now:** {topic.get('why_now', '')}", "", f"**Suggested angle:** {topic.get('suggested_angle', '')}", "", f"**Hook:** {topic.get('hook', '')}", "", "**Key takeaways:**"]
        lines += [f"- {x}" for x in topic.get("key_takeaways", [])]
        if topic.get("caveats"):
            lines += ["", f"**Caveats:** {topic['caveats']}"]
        lines += ["", "**Sources:**"]
        lines += [f"- {url}" for url in topic.get("source_urls", [])]
        lines += [""]
    REPORTS.write_text("\n".join(lines), encoding="utf-8")

    for topic in topics:
        history.append({"date": today, "title": topic.get("title", ""), "content_pillar": topic.get("content_pillar", ""), "angle": topic.get("suggested_angle", "")})
    HISTORY.write_text(json.dumps(history[-300:], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Research complete. Saved {len(topics)} topics to data/research.json and data/reports.md.")
    print("No social posts were published.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"Research failed: {type(exc).__name__}: {exc}")
        sys.exit(1)
