"""Live RSS ingestion, URL/title deduplication, and content-pillar rotation."""
from __future__ import annotations

import hashlib
import os
import random
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

from .config import (
    BANNED_TOPIC_TERMS,
    CONTENT_PREFERENCES,
    HIGH_PRIORITY_PILLARS,
    LIVE_RSS_FEEDS,
    MEME_PILLAR,
    MEME_PREFERENCE,
    NEWS_PREFERENCES,
    NICHE_KEYWORDS,
    PHOTO_USER_AGENT,
    TOP_AI_KEYWORDS,
    TOP_PRIORITY_PILLARS,
    _OFF_BRAND_FEED_TERMS,
)

_TITLE_STOP_WORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "your",
    "just", "how", "why", "what", "are", "was", "were", "has", "have",
    "about", "new", "now", "can", "all", "you", "its", "not", "out",
})

GENERIC_HUB_SEGMENTS = frozenset({
    "news",
    "blog",
    "blogs",
    "press",
    "articles",
    "stories",
    "updates",
    "index",
    "feed",
    "rss",
    "ai",
    "tech",
    "technology",
    "about",
    "home",
    "company",
    "products",
    "features",
    "newsroom",
    "research",
})

GENERIC_HUB_PATHS = frozenset({
    "/features/copilot",
    "/products/ai",
    "/news/ai",
    "/technology/ai",
})


def _normalize_topic_title(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def _contains_banned_topic_term(normalized: str) -> bool:
    """True if a normalized title or hook mentions a personal, relationship, or sexual term."""
    padded = f" {normalized} "
    return any(f" {term} " in padded for term in BANNED_TOPIC_TERMS)


def collect_used_topics(
    history: list[dict], ledger: dict[str, Any] | None = None
) -> tuple[set[str], list[str], list[str]]:
    """Collect normalized used titles, recent raw titles, and recent pillars."""
    used: set[str] = set()
    recent_titles: list[str] = []
    recent_pillars: list[str] = []
    seen_recent: set[str] = set()

    def _add_entry(title: Any, pillar: Any = None) -> None:
        if not isinstance(title, str) or not title.strip():
            return
        clean = title.strip()
        norm = _normalize_topic_title(clean)
        if norm:
            used.add(norm)
            if norm not in seen_recent:
                seen_recent.add(norm)
                recent_titles.append(clean)
        if isinstance(pillar, str) and pillar.strip():
            recent_pillars.append(pillar.strip())

    for item in history:
        if isinstance(item, dict):
            _add_entry(item.get("topic_title", item.get("title", "")), item.get("content_pillar"))

    if isinstance(ledger, dict) and isinstance(ledger.get("items"), dict):
        for item in ledger["items"].values():
            if isinstance(item, dict):
                _add_entry(item.get("source_topic", ""), item.get("content_pillar"))

    return used, recent_titles[-50:], recent_pillars[-6:]


def _normalize_url(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw.startswith(("http://", "https://")):
        return ""
    parsed = urllib.parse.urlsplit(raw)
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    return f"{netloc}{path}" if netloc else ""


def is_specific_article_url(value: Any) -> bool:
    """Return True only for https:// URLs pointing to a specific page/article, not bare homepages."""
    if not isinstance(value, str):
        return False
    raw = value.strip()
    if not raw.startswith("https://"):
        return False
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if not host or "." not in host or parsed.username is not None or parsed.password is not None:
        return False
    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        return False
    clean_path = "/" + "/".join(seg.lower() for seg in segments)
    if clean_path in GENERIC_HUB_PATHS:
        return False
    if len(segments) == 1:
        seg = segments[0].lower()
        if seg in GENERIC_HUB_SEGMENTS or len(seg) < 4:
            return False
    else:
        if all(seg.lower() in GENERIC_HUB_SEGMENTS for seg in segments):
            return False
    return True


def collect_used_urls(history: list[dict], ledger: dict[str, Any] | None = None) -> set[str]:
    """Collect normalized specific article URLs already covered in topic history or publishing ledger."""
    urls: set[str] = set()

    def _add_urls(container: Any) -> None:
        if not isinstance(container, list):
            return
        for raw_url in container:
            if not is_specific_article_url(raw_url):
                continue
            norm = _normalize_url(raw_url)
            if norm:
                urls.add(norm)

    for item in history:
        if isinstance(item, dict):
            _add_urls(item.get("source_urls"))

    if isinstance(ledger, dict) and isinstance(ledger.get("items"), dict):
        for item in ledger["items"].values():
            if isinstance(item, dict):
                _add_urls(item.get("source_urls"))

    return urls


def _title_keywords(norm_title: str) -> set[str]:
    return {
        word
        for word in norm_title.split()
        if len(word) >= 3 and word not in _TITLE_STOP_WORDS
    }


def _is_near_duplicate_title(candidate_norm: str, used_titles: set[str]) -> bool:
    if not candidate_norm:
        return True
    if candidate_norm in used_titles:
        return True
    cand_kw = _title_keywords(candidate_norm)
    if len(cand_kw) < 3:
        return False
    for used_norm in used_titles:
        used_kw = _title_keywords(used_norm)
        if len(used_kw) < 3:
            continue
        overlap = len(cand_kw & used_kw) / min(len(cand_kw), len(used_kw))
        if overlap >= 0.65:
            return True
    return False


def filter_fresh_live_signals(
    signals: list[dict[str, str]],
    used_titles: set[str],
    used_urls: set[str],
) -> list[dict[str, str]]:
    """Drop live signals whose URL or topic was already covered."""
    fresh: list[dict[str, str]] = []
    for sig in signals:
        norm_url = _normalize_url(sig.get("url"))
        norm_title = _normalize_topic_title(sig.get("title"))
        if norm_url and norm_url in used_urls:
            continue
        if norm_title and _is_near_duplicate_title(norm_title, used_titles):
            continue
        fresh.append(sig)
    return fresh


def _normalize_pillar_key(value: str) -> str:
    return value.split(":", 1)[0].strip().casefold()


def pick_preferred_pillars(
    recent_pillars: list[str] | None = None,
    day_seed: str | None = None,
    *,
    mode: str = "meme",
) -> list[str]:
    """Rotate daily categories based on CONTENT_MODE ('meme', 'news', or 'auto')."""
    if mode == "meme":
        return [MEME_PREFERENCE]

    available_preferences = NEWS_PREFERENCES if mode == "news" else CONTENT_PREFERENCES
    recent_norm = {
        _normalize_pillar_key(p)
        for p in (recent_pillars or [])
        if isinstance(p, str) and p.strip()
    }
    fresh_top = [p for p in TOP_PRIORITY_PILLARS if _normalize_pillar_key(p) not in recent_norm]
    fresh_high = [
        p for p in HIGH_PRIORITY_PILLARS
        if p not in TOP_PRIORITY_PILLARS and _normalize_pillar_key(p) not in recent_norm
    ]
    fresh_standard = [
        p for p in available_preferences
        if p not in HIGH_PRIORITY_PILLARS and _normalize_pillar_key(p) not in recent_norm
    ]
    weighted_pool = (fresh_top * 3) + (fresh_high * 2) + fresh_standard
    if len({_normalize_pillar_key(p) for p in weighted_pool}) < 3:
        other_high = [p for p in HIGH_PRIORITY_PILLARS if p not in TOP_PRIORITY_PILLARS]
        standard = [p for p in available_preferences if p not in HIGH_PRIORITY_PILLARS]
        weighted_pool = (list(TOP_PRIORITY_PILLARS) * 3) + (other_high * 2) + standard

    if day_seed is not None:
        seed_key = day_seed.strip()
    else:
        run_salt = os.getenv("GITHUB_RUN_ID") or os.urandom(4).hex()
        seed_key = f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}|{run_salt}"
    offset = int.from_bytes(hashlib.sha256(seed_key.encode("utf-8")).digest()[:4], "big") % len(weighted_pool)
    rotated = weighted_pool[offset:] + weighted_pool[:offset]
    picks: list[str] = []
    seen: set[str] = set()
    for pillar in rotated:
        key = _normalize_pillar_key(pillar)
        if key not in seen:
            seen.add(key)
            picks.append(pillar)
        if len(picks) == 3:
            break

    if mode == "auto":
        meme_key = _normalize_pillar_key(MEME_PILLAR)
        meme_in_recent_runs = any(
            _normalize_pillar_key(p) == meme_key
            for p in (recent_pillars or [])[-3:]
            if isinstance(p, str)
        )
        if not meme_in_recent_runs:
            picks = [p for p in picks if _normalize_pillar_key(p) != meme_key]
            if len(picks) >= 3:
                picks = picks[:2]
            picks.append(MEME_PREFERENCE)
    return picks


def parse_rss_feed_items(xml_bytes: bytes, source_name: str, limit: int = 5) -> list[dict[str, str]]:
    """Parse RSS or Atom XML into clean live trend items, skipping off-brand/tragedy news."""
    if not xml_bytes or limit <= 0:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []

    atom_ns = "{http://www.w3.org/2005/Atom}"
    raw_items: list[tuple[str, str]] = []

    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if title and link.startswith("https://"):
            raw_items.append((title, link))

    if not raw_items:
        for entry in root.findall(f".//{atom_ns}entry"):
            title = (entry.findtext(f"{atom_ns}title") or "").strip()
            link = ""
            for link_el in entry.findall(f"{atom_ns}link"):
                href = (link_el.attrib.get("href") or "").strip()
                rel = (link_el.attrib.get("rel") or "alternate").strip()
                if href.startswith("https://") and rel in ("alternate", ""):
                    link = href
                    break
            if title and link:
                raw_items.append((title, link))

    results: list[dict[str, str]] = []
    for title, url in raw_items:
        clean_title = " ".join(title.split())
        lower_title = clean_title.casefold()
        if any(
            re.search(rf"(?<![a-z0-9]){re.escape(bad)}(?![a-z0-9])", lower_title)
            for bad in _OFF_BRAND_FEED_TERMS
        ):
            continue
        results.append({"source": source_name, "title": clean_title, "url": url})
        if len(results) >= limit:
            break
    return results


def prioritize_ai_signals(
    signals: list[dict[str, str]],
    *,
    shuffle_tiers: bool = False,
) -> list[dict[str, str]]:
    """Put Claude, Anthropic, OpenAI, ChatGPT, Gemini, and NVIDIA signals first."""
    def _is_top_ai(entry: dict[str, str]) -> bool:
        text = f"{entry.get('title', '')} {entry.get('source', '')}".casefold()
        return any(kw in text for kw in TOP_AI_KEYWORDS)

    ai_items = [entry for entry in signals if _is_top_ai(entry)]
    other_items = [entry for entry in signals if not _is_top_ai(entry)]
    if shuffle_tiers:
        rng = random.SystemRandom()
        rng.shuffle(ai_items)
        rng.shuffle(other_items)
    return ai_items + other_items


def _is_niche_signal(entry: dict[str, str]) -> bool:
    """True when a headline mentions an on-niche AI or tech company, product, or term (whole words)."""
    text = str(entry.get("title", "")).casefold()
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", text) for kw in NICHE_KEYWORDS
    )


def fetch_live_trend_signals(max_items: int = 18) -> list[dict[str, str]]:
    """Fetch fresh AI and tech news from the configured feeds, keeping only on-niche headlines."""
    collected: list[dict[str, str]] = []
    seen_titles: set[str] = set()
    pool_limit = max(max_items + 6, 24)

    def _add(entry: dict[str, str]) -> None:
        if not _is_niche_signal(entry):
            return
        norm = _normalize_topic_title(entry.get("title", ""))
        if not norm or norm in seen_titles:
            return
        seen_titles.add(norm)
        collected.append(entry)

    for source_name, feed_url in LIVE_RSS_FEEDS:
        if len(collected) >= pool_limit:
            break
        try:
            req = urllib.request.Request(
                feed_url,
                headers={
                    "User-Agent": PHOTO_USER_AGENT,
                    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
                },
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read(256 * 1024)
            for entry in parse_rss_feed_items(raw, source_name, limit=3):
                _add(entry)
                if len(collected) >= pool_limit:
                    break
        except Exception:
            continue

    prioritized = prioritize_ai_signals(collected, shuffle_tiers=True)[:max_items]
    print(f"Fetched {len(prioritized)} live AI/tech news signals.")
    return prioritized
