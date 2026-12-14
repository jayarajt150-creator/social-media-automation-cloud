"""Generate AI and tech news/meme posts and 4-slide carousels for LinkedIn and Instagram.

Orchestrates modular components in scripts/social_ops/ while preserving a stable
top-level interface for CLI execution and unit tests. This module only generates
local files—it has no social publishing or Cloudinary upload logic.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from social_ops.config import (  # noqa: E402
    BANNED_OVERCLAIM_PHRASES,
    BANNED_SLOP_PHRASES,
    BANNED_TOPIC_TERMS,
    BRAND_VISUAL_REGISTRY,
    CAROUSEL_DIR,
    CONTENT_FILE,
    CONTENT_HISTORY_FILE,
    CONTENT_PREFERENCES,
    EDITORIAL_THEMES,
    FONTS_DIR,
    HEIGHT,
    HIGH_PRIORITY_PILLARS,
    LEDGER_FILE,
    LIVE_RSS_FEEDS,
    MAX_IMAGE_BYTES,
    MEME_ONLY,
    MEME_PILLAR,
    MEME_PREFERENCE,
    NEWS_PREFERENCES,
    NEWS_THEME,
    NICHE_KEYWORDS,
    PHOTO_USER_AGENT,
    PILLAR_BADGE_LABELS,
    PILLAR_FALLBACK_QUERIES,
    PILLAR_FOOTER_TAGS,
    PRACTICAL_PILLARS,
    PUBLISHING_DIR,
    ROOT,
    TOP_AI_KEYWORDS,
    TOP_PRIORITY_PILLARS,
    VALID_CONTENT_MODES,
    WIDTH,
    _OFF_BRAND_FEED_TERMS,
    get_content_mode,
    get_theme,
)
from social_ops.gemini import (  # noqa: E402
    _decode_json_object,
    _extract_grounding_urls,
    _gemini_error_message,
    _post_gemini_once,
    _retry_after_seconds,
    configured_gemini_models,
    parse_gemini_response,
)
from social_ops.media import (  # noqa: E402
    _clean_photo_query,
    _download_logo_rgba,
    _download_photo_url,
    _is_restricted_license,
    _load_image_from_bytes,
    _match_brand_entry,
    cover_person_for,
    fetch_brand_logo as _fetch_brand_logo_impl,
    fetch_cover_image as _fetch_cover_image_impl,
    fetch_openverse_image,
    fetch_pexels_image,
    fetch_person_portrait,
    fetch_pixabay_image,
    fetch_unsplash_image,
    fetch_wikimedia_image,
    fetch_wikipedia_image,
    generate_cover_image_gemini,
    resolve_brand_visual_context,
    story_featured_person,
)
from social_ops.prompts import (  # noqa: E402
    _build_meme_topic_prompt,
    build_prompt as _build_prompt_impl,
    build_topic_prompt as _build_topic_prompt_impl,
)
from social_ops.renderer import (  # noqa: E402
    _apply_blurred_photo_backdrop,
    _apply_fullbleed_photo_backdrop,
    _apply_portrait_stage_backdrop,
    _brand_text,
    _clean_display_headline,
    _draw_category_pill,
    _draw_editorial_divider,
    _fit_cover_image,
    _grade_editorial_photo,
    _is_howto_content,
    _paste_brand_logo_medallion,
    _paste_glass_card,
    _short_brand_text,
    draw_highlighted_headline,
    draw_wrapped,
    find_highlight_span,
    font,
    format_category_badge,
    format_footer_tag,
    measure_paragraphs_height,
    render_carousel as _render_carousel_impl,
    render_linkedin_poster,
    render_slide,
    wrap_by_pixels,
    wrap_paragraphs,
)
from social_ops.trends import (  # noqa: E402
    GENERIC_HUB_PATHS,
    GENERIC_HUB_SEGMENTS,
    _TITLE_STOP_WORDS,
    _contains_banned_topic_term,
    _is_near_duplicate_title,
    _is_niche_signal,
    _normalize_pillar_key,
    _normalize_topic_title,
    _normalize_url,
    collect_used_topics,
    collect_used_urls,
    fetch_live_trend_signals,
    filter_fresh_live_signals,
    is_specific_article_url,
    parse_rss_feed_items,
    pick_preferred_pillars as _pick_preferred_pillars_impl,
    prioritize_ai_signals,
)
from social_ops.validators import (  # noqa: E402
    _registry_person_names,
    _strip_inline_hashtags,
    _validate_topic as _validate_topic_impl,
    check_meme_copy,
    clean_text,
    normalize_hashtags,
    validate_content,
    verify_source_url_reachable,
)

# Keep urllib.request explicitly referenced at module level for test mock targets.
_URLLIB_REQUEST = urllib.request


def active_content_mode() -> str:
    return get_content_mode(meme_only_fallback=bool(MEME_ONLY))


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def pick_preferred_pillars(
    recent_pillars: list[str] | None = None,
    day_seed: str | None = None,
    *,
    mode: str | None = None,
) -> list[str]:
    return _pick_preferred_pillars_impl(
        recent_pillars,
        day_seed=day_seed,
        mode=mode or active_content_mode(),
    )


def build_topic_prompt(
    history_titles: list[str],
    recent_pillars: list[str] | None = None,
    retry_reason: str | None = None,
    live_signals: list[dict[str, str]] | None = None,
    *,
    mode: str | None = None,
) -> str:
    return _build_topic_prompt_impl(
        history_titles,
        recent_pillars=recent_pillars,
        retry_reason=retry_reason,
        live_signals=live_signals,
        mode=mode or active_content_mode(),
    )


def build_prompt(
    topic: dict,
    retry_reason: str | None = None,
    *,
    mode: str | None = None,
) -> str:
    return _build_prompt_impl(
        topic,
        retry_reason=retry_reason,
        mode=mode or active_content_mode(),
    )


def _validate_topic(
    topic: Any,
    used_titles: set[str],
    used_urls: set[str] | None = None,
    *,
    mode: str | None = None,
) -> dict[str, Any]:
    return _validate_topic_impl(
        topic,
        used_titles,
        used_urls=used_urls,
        mode=mode or active_content_mode(),
    )


def _post_gemini(
    api_key: str,
    model: str,
    prompt_text: str,
    *,
    use_search_grounding: bool = False,
) -> dict[str, Any]:
    models = configured_gemini_models(model)
    last_error: Exception | None = None

    for candidate_model in models:
        if use_search_grounding:
            try:
                return _post_gemini_once(
                    api_key,
                    candidate_model,
                    prompt_text,
                    use_search_grounding=True,
                    max_attempts=1,
                )
            except (RuntimeError, ValueError) as exc:
                print(
                    f"Google Search grounding unavailable for {candidate_model} ({exc}); "
                    "falling back to standard JSON mode."
                )
        try:
            return _post_gemini_once(
                api_key, candidate_model, prompt_text, use_search_grounding=False
            )
        except RuntimeError as exc:
            last_error = exc
            print(f"Gemini model {candidate_model} failed ({exc}); trying fallback if configured.")

    assert last_error is not None
    raise last_error


def select_topic(
    history: list[dict],
    api_key: str,
    model: str,
    *,
    ledger: dict[str, Any] | None = None,
    max_attempts: int = 3,
    live_signals: list[dict[str, str]] | None = None,
    verify_urls: bool = False,
) -> dict[str, Any]:
    mode = active_content_mode()
    used, recent_titles, recent_pillars = collect_used_topics(history, ledger)
    used_urls = collect_used_urls(history, ledger)
    fresh_signals = (
        filter_fresh_live_signals(live_signals, used, used_urls)
        if live_signals
        else live_signals
    )
    last_error: Exception | None = None
    retry_reason: str | None = None

    for attempt in range(1, max_attempts + 1):
        prompt = build_topic_prompt(
            recent_titles,
            recent_pillars,
            retry_reason=retry_reason,
            live_signals=fresh_signals,
            mode=mode,
        )
        try:
            topic = _post_gemini(api_key, model, prompt, use_search_grounding=True)
            validated = _validate_topic(topic, used, used_urls=used_urls, mode=mode)
            if verify_urls:
                reachable = [
                    u for u in validated["source_urls"] if verify_source_url_reachable(u)
                ]
                if not reachable:
                    raise ValueError(
                        "None of the cited source_urls could be reached; pick a live, verifiable article URL."
                    )
                validated["source_urls"] = reachable
            return validated
        except ValueError as exc:
            last_error = exc
            retry_reason = str(exc)
            if attempt < max_attempts:
                print(f"Topic validation failed (attempt {attempt}/{max_attempts}): {exc}; retrying.")
                continue
            raise

    assert last_error is not None
    raise last_error


def request_gemini(
    api_key: str,
    model: str,
    topic: dict[str, Any],
    *,
    max_attempts: int = 3,
) -> dict[str, Any]:
    mode = active_content_mode()
    last_error: Exception | None = None
    retry_reason: str | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            raw = _post_gemini(api_key, model, build_prompt(topic, retry_reason=retry_reason, mode=mode))
            normalized = validate_content(raw)
            check_meme_copy(topic, normalized)
            return normalized
        except ValueError as exc:
            last_error = exc
            retry_reason = str(exc)
            if attempt < max_attempts:
                print(f"Generated content failed validation (attempt {attempt}/{max_attempts}): {exc}; retrying.")
                continue
            raise
    assert last_error is not None
    raise last_error


def fetch_brand_logo(brand_ctx: dict[str, Any]):
    return _fetch_brand_logo_impl(brand_ctx, download_logo_fn=_download_logo_rgba)


def fetch_cover_image(
    topic: dict,
    image_prompt: str = "",
    api_key: str = "",
    search_query: str = "",
    person_name: str = "",
):
    return _fetch_cover_image_impl(
        topic,
        image_prompt=image_prompt,
        api_key=api_key,
        search_query=search_query,
        person_name=person_name,
        format_category_badge_fn=format_category_badge,
        portrait_fn=fetch_person_portrait,
        unsplash_fn=fetch_unsplash_image,
        pixabay_fn=fetch_pixabay_image,
        pexels_fn=fetch_pexels_image,
        gemini_image_fn=generate_cover_image_gemini,
        openverse_fn=fetch_openverse_image,
        wikimedia_fn=fetch_wikimedia_image,
        wikipedia_fn=fetch_wikipedia_image,
    )


def render_carousel(
    slides: list[dict],
    topic_title: str,
    pillar: str = "",
    cover_image=None,
    theme: dict[str, Any] | None = None,
    brand_logo=None,
    brand_badge_bg: tuple[int, int, int] = (255, 255, 255),
    portrait_stage: bool = False,
) -> list[str]:
    return _render_carousel_impl(
        slides,
        topic_title,
        pillar,
        cover_image=cover_image,
        theme=theme,
        brand_logo=brand_logo,
        brand_badge_bg=brand_badge_bg,
        portrait_stage=portrait_stage,
        carousel_dir=CAROUSEL_DIR,
    )


def demo_content(topic: dict) -> dict[str, Any]:
    """Deterministic placeholder copy for layout checks. It is labelled as sample data, not news."""
    title = topic.get("title", "SAMPLE: layout test story")
    angle = topic.get("suggested_angle", "Placeholder copy used only to test poster and slide layout.")
    hook = topic.get("hook", "Sample hook for layout testing")
    takeaways = topic.get("key_takeaways", [])
    point1 = takeaways[0] if len(takeaways) > 0 else "Sample fact one: replace with a verified, sourced point."
    point2 = takeaways[1] if len(takeaways) > 1 else "Sample fact two: replace with a verified, sourced point."
    return {
        "linkedin": {
            "hook": hook,
            "highlight": "layout testing",
            "body": f"{angle}\n\n{point1}\n\n{point2}",
            "cta": "Which part of this story would you check first?",
            "hashtags": ["AINews", "TechNews"],
        },
        "instagram": {
            "caption": f"{title}\n\n{angle}\n\nSource: sample data for layout testing only.",
            "hashtags": ["AINews", "TechNews"],
            "image_search_query": "data center servers dark",
            "slides": [
                {"headline": "SAMPLE: story setup", "highlight": "story setup", "body": hook},
                {"headline": "SAMPLE: what happened", "highlight": "what happened", "body": point1},
                {"headline": "SAMPLE: why it matters", "highlight": "why it matters", "body": point2},
                {
                    "headline": "SAMPLE: takeaway",
                    "highlight": "takeaway",
                    "body": "Replace this placeholder with a sourced takeaway and a question for readers.",
                },
            ],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate AI news/meme posts and 4-slide carousels.")
    parser.add_argument("--dry-run", action="store_true", help="Use deterministic sample copy; do not call APIs.")
    args = parser.parse_args()

    mode = active_content_mode()
    history = load_json(CONTENT_HISTORY_FILE, [])
    if not isinstance(history, list):
        raise ValueError("Publishing content history must be a JSON array.")
    ledger = load_json(LEDGER_FILE, {}) if LEDGER_FILE.exists() else {}

    if args.dry_run:
        topic = {
            "content_pillar": MEME_PILLAR if mode == "meme" else "AI NEWS",
            "title": "SAMPLE: layout test story",
            "why_now": "Dry-run placeholder; no live sources are fetched.",
            "key_takeaways": [
                "Sample fact one: replace with a verified, sourced point.",
                "Sample fact two: replace with a verified, sourced point.",
            ],
            "suggested_angle": "Placeholder copy used only to test poster and slide layout.",
            "hook": "Sample hook for layout testing",
            "image_search_query": "data center servers dark",
            "source_urls": ["https://example.com/sample-source"],
        }
        content = validate_content(demo_content(topic))
        model_used = "deterministic-dry-run"
        api_key = ""
    else:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        model = os.getenv("GEMINI_MODEL", "").strip()
        if not api_key or not model:
            raise ValueError("Missing GitHub Secrets: GEMINI_API_KEY and/or GEMINI_MODEL.")
        live_signals = fetch_live_trend_signals()
        topic = select_topic(
            history,
            api_key,
            model,
            ledger=ledger,
            live_signals=live_signals,
            verify_urls=True,
        )
        content = request_gemini(api_key, model, topic)
        model_used = model

    theme = get_theme(topic.get("title", ""))
    slides = content["instagram"]["slides"]
    brand_ctx = resolve_brand_visual_context(topic, content["linkedin"]["hook"])
    cover_person = cover_person_for(topic, content["linkedin"]["hook"])
    cover_image = (
        None
        if args.dry_run
        else fetch_cover_image(
            topic,
            content["instagram"].get("cover_image_prompt", ""),
            api_key=api_key,
            search_query=content["instagram"].get("image_search_query", ""),
            person_name=cover_person,
        )
    )
    brand_logo = None if args.dry_run else fetch_brand_logo(brand_ctx)
    portrait_stage = cover_image is not None and bool(cover_person)
    image_paths = render_carousel(
        slides,
        topic.get("title", ""),
        topic.get("content_pillar", ""),
        cover_image=cover_image,
        theme=theme,
        brand_logo=brand_logo,
        brand_badge_bg=brand_ctx["badge_bg"],
        portrait_stage=portrait_stage,
    )
    poster_path = CAROUSEL_DIR / "linkedin_poster.png"
    render_linkedin_poster(
        headline=content["linkedin"]["hook"],
        body=content["linkedin"]["body"],
        topic_title=topic.get("title", ""),
        output=poster_path,
        pillar=topic.get("content_pillar", ""),
        cover_image=cover_image,
        highlight=content["linkedin"].get("highlight"),
        theme=theme,
        brand_logo=brand_logo,
        brand_badge_bg=brand_ctx["badge_bg"],
        portrait_stage=portrait_stage,
    )
    poster_relative = poster_path.relative_to(ROOT).as_posix()
    linkedin_payload = {
        **content["linkedin"],
        "poster_path": poster_relative,
        "image_dimensions": f"{WIDTH}x{HEIGHT}",
    }
    package = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "generated_not_published",
        "publishing_enabled": False,
        "content_mode": mode,
        "source_topic": topic,
        "model": model_used,
        "theme": theme["name"],
        "layout": theme["layout"],
        "has_real_photo": cover_image is not None,
        "featured_person": brand_ctx["person"],
        "brand_logo_loaded": brand_logo is not None,
        "linkedin": linkedin_payload,
        "instagram": {
            "caption": content["instagram"]["caption"],
            "hashtags": content["instagram"]["hashtags"],
            "slides": slides,
            "image_paths": image_paths,
            "image_dimensions": f"{WIDTH}x{HEIGHT}",
        },
        "safety": {
            "published": False,
            "cloudinary_uploaded": False,
            "note": "Generation only. No social publishing or image upload is performed by this script.",
        },
    }
    save_json(CONTENT_FILE, package)
    if not args.dry_run:
        history.append({
            "generated_at": package["generated_at"],
            "topic_title": topic.get("title", ""),
            "content_pillar": topic.get("content_pillar", ""),
            "theme": theme["name"],
            "status": "generated_not_published",
            "source_urls": topic.get("source_urls", []),
        })
        save_json(CONTENT_HISTORY_FILE, history[-300:])

    print("Content generation completed.")
    print(f"Content mode: {mode}")
    print(f"Topic: {topic.get('title', '')}")
    print(f"Pillar: {topic.get('content_pillar', '')}")
    print(f"Visual theme: {theme['name']} ({theme['layout']}), real photo: {cover_image is not None}")
    print("LinkedIn post: generated")
    print(f"LinkedIn poster: 1 at {WIDTH}x{HEIGHT}")
    print(f"Instagram slides: {len(image_paths)} at {WIDTH}x{HEIGHT}")
    print(f"Package: {CONTENT_FILE.relative_to(ROOT).as_posix()}")
    print("Safety: no Cloudinary upload and no social publishing occurred.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"Content generation failed: {type(exc).__name__}: {exc}")
        sys.exit(1)
