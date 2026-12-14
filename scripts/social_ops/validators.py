"""Validation rules for generated topics, copy quality, safety, and source URLs."""
from __future__ import annotations

import re
import urllib.error
import urllib.request
from typing import Any

from .config import (
    BANNED_OVERCLAIM_PHRASES,
    BANNED_SLOP_PHRASES,
    BRAND_VISUAL_REGISTRY,
    MEME_PILLAR,
    PHOTO_USER_AGENT,
)
from .trends import (
    _contains_banned_topic_term,
    _is_near_duplicate_title,
    _normalize_topic_title,
    _normalize_url,
    is_specific_article_url,
)


def verify_source_url_reachable(url: str, timeout: int = 8) -> bool:
    """Verify a cited https:// article URL is reachable (rejecting DNS errors and 404/410 dead links)."""
    if not is_specific_article_url(url):
        return False
    headers = {"User-Agent": PHOTO_USER_AGENT, "Accept": "text/html,application/xhtml+xml,*/*"}
    for method in ("HEAD", "GET"):
        req_headers = dict(headers)
        if method == "GET":
            req_headers["Range"] = "bytes=0-1023"
        req = urllib.request.Request(url, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                return 200 <= status < 400
        except urllib.error.HTTPError as exc:
            if exc.code in {405, 501} and method == "HEAD":
                continue
            if exc.code in {401, 403, 429}:
                # Paywall or anti-bot gate on a live publication domain.
                return True
            return False
        except (urllib.error.URLError, TimeoutError, OSError):
            return False
    return False


def _validate_topic(
    topic: Any,
    used_titles: set[str],
    used_urls: set[str] | None = None,
    *,
    mode: str = "meme",
) -> dict[str, Any]:
    if not isinstance(topic, dict):
        raise ValueError("Generated topic must be a JSON object.")

    required = [
        "content_pillar",
        "title",
        "why_now",
        "key_takeaways",
        "suggested_angle",
        "hook",
        "source_urls",
    ]
    missing = [key for key in required if key not in topic]
    if missing:
        raise ValueError(f"Generated topic missing required keys: {', '.join(missing)}")

    title = topic.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Generated topic title must be a non-empty string.")
    normalized_title = _normalize_topic_title(title)
    if _is_near_duplicate_title(normalized_title, used_titles):
        raise ValueError("Generated topic title repeats or closely duplicates a previously used title.")
    if _contains_banned_topic_term(normalized_title):
        raise ValueError(
            "Generated topic is about a real person's private life or sexual content; "
            "pick a verified business, product, or technology story instead."
        )

    for key in ("hook", "suggested_angle", "why_now", "content_pillar"):
        value = topic.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Generated topic field '{key}' must be a non-empty string.")

    if mode == "meme":
        topic["content_pillar"] = MEME_PILLAR
    elif mode == "news" and str(topic.get("content_pillar", "")).strip().upper() == MEME_PILLAR:
        raise ValueError("AI MEMES is disabled when CONTENT_MODE=news.")

    if not isinstance(topic.get("image_search_query"), str) or not topic["image_search_query"].strip():
        topic["image_search_query"] = " ".join(re.findall(r"[A-Za-z0-9]+", title)[:4])
    for opt_str_key in ("featured_person", "brand_name", "brand_domain"):
        val = topic.get(opt_str_key)
        topic[opt_str_key] = val.strip() if isinstance(val, str) else ""

    key_takeaways = topic.get("key_takeaways")
    if not isinstance(key_takeaways, list) or not (2 <= len(key_takeaways) <= 4):
        raise ValueError("Generated topic key_takeaways must be a list of 2 to 4 strings.")
    if any(not isinstance(item, str) or not item.strip() for item in key_takeaways):
        raise ValueError("Generated topic key_takeaways must contain only non-empty strings.")

    if _contains_banned_topic_term(_normalize_topic_title(topic.get("hook", ""))):
        raise ValueError("Generated topic hook is about a real person's private life or sexual content.")

    source_urls = topic.get("source_urls")
    if not isinstance(source_urls, list):
        raise ValueError("Generated topic source_urls must be a list.")
    if not source_urls:
        raise ValueError("Generated topic must cite at least one https:// source URL.")
    if any(not isinstance(item, str) or not item.startswith("https://") for item in source_urls):
        raise ValueError("Generated topic source_urls must contain only https:// URLs.")
    if any(not is_specific_article_url(item) for item in source_urls):
        raise ValueError(
            "Generated topic source_urls must cite specific article URLs, "
            "not bare homepages or generic news landing pages."
        )
    if used_urls and any(_normalize_url(u) in used_urls for u in source_urls):
        raise ValueError("Generated topic source_urls repeats a previously covered article URL.")

    return topic


def clean_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Generated field '{field}' must be a non-empty string.")
    return value.strip()


def normalize_hashtags(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("Hashtags must be a list.")
    tags = []
    for item in value[:5]:
        if isinstance(item, str) and item.strip():
            tag = re.sub(r"[^A-Za-z0-9_]", "", item.strip().lstrip("#"))
            if tag:
                tags.append("#" + tag)
    return tags


def _strip_inline_hashtags(value: str, field: str) -> str:
    """Remove hashtags written inside body text; they are published from the hashtags list instead."""
    cleaned = re.sub(r"\s*#\w+", "", value).strip()
    if not cleaned:
        raise ValueError(f"Generated field '{field}' is empty after removing hashtags.")
    return cleaned


def validate_content(content: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(content, dict):
        raise ValueError("Generated content must be a JSON object.")
    linkedin, instagram = content.get("linkedin"), content.get("instagram")
    if not isinstance(linkedin, dict) or not isinstance(instagram, dict):
        raise ValueError("Generated content must include linkedin and instagram objects.")

    normalized_linkedin: dict[str, Any] = {
        "hook": clean_text(linkedin.get("hook"), "linkedin.hook"),
        "body": clean_text(linkedin.get("body"), "linkedin.body"),
        "cta": _strip_inline_hashtags(clean_text(linkedin.get("cta"), "linkedin.cta"), "linkedin.cta"),
        "hashtags": normalize_hashtags(linkedin.get("hashtags")),
    }
    linkedin_highlight = linkedin.get("highlight")
    if isinstance(linkedin_highlight, str) and linkedin_highlight.strip():
        normalized_linkedin["highlight"] = linkedin_highlight.strip()

    slides = instagram.get("slides")
    if not isinstance(slides, list) or len(slides) != 4:
        raise ValueError("Instagram carousel must contain exactly four slides.")
    normalized_slides = []
    for index, slide in enumerate(slides, 1):
        if not isinstance(slide, dict):
            raise ValueError(f"Instagram slide {index} must be an object.")
        headline = clean_text(slide.get("headline"), f"instagram.slides[{index}].headline")
        body = clean_text(slide.get("body"), f"instagram.slides[{index}].body")
        entry: dict[str, Any] = {
            "headline": headline,
            "body": body,
            "alt_text": f"Slide {index} – {headline}",
        }
        highlight = slide.get("highlight")
        if isinstance(highlight, str) and highlight.strip():
            entry["highlight"] = highlight.strip()
        normalized_slides.append(entry)

    instagram_payload: dict[str, Any] = {
        "caption": _strip_inline_hashtags(clean_text(instagram.get("caption"), "instagram.caption"), "instagram.caption"),
        "hashtags": normalize_hashtags(instagram.get("hashtags")),
        "slides": normalized_slides,
    }
    if not re.search(r"\bsources?\b", instagram_payload["caption"], flags=re.IGNORECASE):
        raise ValueError("Instagram caption must name its source(s), for example 'Source: Reuters'.")
    for optional_key in ("cover_image_prompt", "image_search_query"):
        val = instagram.get(optional_key)
        if isinstance(val, str) and val.strip():
            instagram_payload[optional_key] = val.strip()

    combined_copy = " ".join([
        normalized_linkedin["hook"],
        normalized_linkedin["body"],
        normalized_linkedin["cta"],
        instagram_payload["caption"],
        *(f"{s['headline']} {s['body']}" for s in normalized_slides),
    ]).casefold()
    for phrase in BANNED_OVERCLAIM_PHRASES:
        if re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", combined_copy):
            raise ValueError(
                f"Generated copy overclaims with '{phrase}'. Match the strength of the source (for example 'could slow')."
            )
    for phrase in BANNED_SLOP_PHRASES:
        if re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", combined_copy):
            raise ValueError(
                f"Generated copy contains banned AI-slop phrase '{phrase}'. Rewrite naturally with concrete specifics."
            )

    return {"linkedin": normalized_linkedin, "instagram": instagram_payload}


def _registry_person_names() -> list[str]:
    names = {str(entry.get("person") or "").strip() for entry in BRAND_VISUAL_REGISTRY}
    return sorted(name for name in names if name)


def check_meme_copy(topic: dict, content: dict[str, Any]) -> None:
    """Reject meme copy that names a real public figure from the registry (joke-based likeness rule)."""
    if not isinstance(topic, dict) or topic.get("content_pillar", "").strip().upper() != MEME_PILLAR:
        return
    slides = content.get("instagram", {}).get("slides", []) if isinstance(content, dict) else []
    copy = " ".join([
        content.get("linkedin", {}).get("hook", ""),
        content.get("linkedin", {}).get("body", ""),
        content.get("instagram", {}).get("caption", ""),
        *(f"{s.get('headline', '')} {s.get('body', '')}" for s in slides),
    ]).casefold()
    names = _registry_person_names()
    featured = str(topic.get("featured_person") or "").strip()
    if featured:
        names.append(featured)
    for name in names:
        if re.search(rf"(?<![a-z0-9]){re.escape(name.casefold())}(?![a-z0-9])", copy):
            raise ValueError(
                f"AI MEMES copy names a real public figure ('{name}'). Use generic or unnamed people instead."
            )
