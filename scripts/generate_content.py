"""Generate LinkedIn copy, a LinkedIn poster, and a four-slide Instagram carousel.

This module only generates local files. It has no social publishing or Cloudinary
integration. Use --dry-run for deterministic local rendering without API access.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
PUBLISHING_DIR = ROOT / "data" / "publishing"
CONTENT_FILE = PUBLISHING_DIR / "latest_content.json"
CONTENT_HISTORY_FILE = PUBLISHING_DIR / "content_history.json"
LEDGER_FILE = PUBLISHING_DIR / "publishing_ledger.json"
CAROUSEL_DIR = PUBLISHING_DIR / "carousel"
WIDTH, HEIGHT = 1080, 1350
MAX_IMAGE_BYTES = 8 * 1024 * 1024

CONTENT_PREFERENCES = [
    "Digital marketing and SEO",
    "AI tools and automation",
    "Social media marketing",
    "Business growth and entrepreneurship",
    "Personal branding and marketing insights",
    "X (Twitter) for real-time marketing buzz",
    "New famous game releases and features",
    "New popular movies and audience reviews",
    "Current social media trends",
]

NEWS_THEME = {
    "bg": "#000000",
    "card_hero": "#0B0E11",
    "card_body": "#0D1117",
    "outline": "#232A34",
    "divider": "#6B7280",
    "accent": "#10E893",
    "accent_text": "#000000",
    "title": "#FFFFFF",
    "body": "#D1D5DB",
    "muted": "#9CA3AF",
    "hero_title": "#FFFFFF",
    "hero_body": "#E5E7EB",
}


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _normalize_topic_title(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def collect_used_topics(history: list[dict], ledger: dict[str, Any] | None = None) -> tuple[set[str], list[str], list[str]]:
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
                _add_entry(item.get("source_topic", ""))

    return used, recent_titles[-50:], recent_pillars[-5:]


def build_topic_prompt(
    history_titles: list[str],
    recent_pillars: list[str] | None = None,
    retry_reason: str | None = None,
) -> str:
    lines = [
        "Propose ONE fresh, timely topic for a digital marketer, creator, and tech-savvy business audience.",
        "Choose a topic from one of these content pillars:",
    ]
    for pref in CONTENT_PREFERENCES:
        lines.append(f"- {pref}")
    if recent_pillars:
        lines.append(
            "Recently used pillars (prefer a different pillar for variety when possible): "
            + ", ".join(recent_pillars[-3:])
        )
    lines.extend([
        "Do not repeat any listed title (case-insensitive) or closely reword an already-covered topic.",
        "Return only a JSON object with keys: content_pillar, title, why_now, key_takeaways, suggested_angle, hook, caveats, source_urls.",
        "key_takeaways must be a list of 2 to 4 concrete strings.",
        "caveats must be a non-empty sentence, even when the caveat is minor (for example: 'Verify claims against current platform documentation.').",
        "hook must be a complete sentence under 15 words.",
        "source_urls must be a list of real https:// URLs supporting the topic (may be empty only if no verified source URL is available; never invent URLs).",
        "Use only facts and claims you can support. Do not invent statistics, quotes, customer stories, or case studies.",
    ])
    if history_titles:
        lines.append("Previously used titles (do not repeat):")
        for title in history_titles:
            if isinstance(title, str) and title.strip():
                lines.append(f"- {title.strip()}")
    else:
        lines.append("Previously used titles (do not repeat): none")
    if retry_reason:
        lines.append(f"IMPORTANT — your previous attempt was rejected because: {retry_reason}. Fix this issue.")
    lines.append("Return valid JSON only.")
    return "\n".join(lines)


def _validate_topic(topic: Any, used_titles: set[str]) -> dict[str, Any]:
    if not isinstance(topic, dict):
        raise ValueError("Generated topic must be a JSON object.")

    required = [
        "content_pillar",
        "title",
        "why_now",
        "key_takeaways",
        "suggested_angle",
        "hook",
        "caveats",
        "source_urls",
    ]
    missing = [key for key in required if key not in topic]
    if missing:
        raise ValueError(f"Generated topic missing required keys: {', '.join(missing)}")

    title = topic.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Generated topic title must be a non-empty string.")
    normalized_title = _normalize_topic_title(title)
    if not normalized_title or normalized_title in used_titles:
        raise ValueError("Generated topic title repeats a previously used title.")

    for key in ("hook", "suggested_angle", "why_now", "content_pillar"):
        value = topic.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Generated topic field '{key}' must be a non-empty string.")

    caveats = topic.get("caveats")
    if not isinstance(caveats, str) or not caveats.strip():
        print("Gemini returned empty caveats; using default.")
        topic["caveats"] = "Verify claims and adapt guidance to your audience and context."

    key_takeaways = topic.get("key_takeaways")
    if not isinstance(key_takeaways, list) or not (2 <= len(key_takeaways) <= 4):
        raise ValueError("Generated topic key_takeaways must be a list of 2 to 4 strings.")
    if any(not isinstance(item, str) or not item.strip() for item in key_takeaways):
        raise ValueError("Generated topic key_takeaways must contain only non-empty strings.")

    source_urls = topic.get("source_urls")
    if not isinstance(source_urls, list):
        raise ValueError("Generated topic source_urls must be a list.")
    if any(not isinstance(item, str) or not item.startswith("https://") for item in source_urls):
        raise ValueError("Generated topic source_urls must contain only https:// URLs.")

    return topic


def configured_gemini_models(primary_model: str) -> list[str]:
    fallbacks_raw = os.getenv("GEMINI_FALLBACK_MODELS", "")
    candidates = [primary_model.strip()] + [
        item.strip() for item in fallbacks_raw.split(",") if item.strip()
    ]
    seen: set[str] = set()
    return [m for m in candidates if m and not (m in seen or seen.add(m))]


def select_topic(
    history: list[dict],
    api_key: str,
    model: str,
    *,
    ledger: dict[str, Any] | None = None,
    max_attempts: int = 2,
) -> dict[str, Any]:
    used, recent_titles, recent_pillars = collect_used_topics(history, ledger)
    last_error: Exception | None = None
    retry_reason: str | None = None

    for attempt in range(1, max_attempts + 1):
        prompt = build_topic_prompt(recent_titles, recent_pillars, retry_reason=retry_reason)
        try:
            topic = _post_gemini(api_key, model, prompt, use_search_grounding=True)
            return _validate_topic(topic, used)
        except ValueError as exc:
            last_error = exc
            retry_reason = str(exc)
            if attempt < max_attempts:
                print(f"Topic validation failed (attempt {attempt}/{max_attempts}): {exc}; retrying.")
                continue
            raise

    assert last_error is not None
    raise last_error


def build_prompt(topic: dict, retry_reason: str | None = None) -> str:
    payload: dict[str, Any] = {
        "task": "Create a high-quality social content package for a digital marketer.",
        "source_topic": topic,
        "audience": "business owners, marketers, creators, and professionals interested in practical digital growth",
        "content_preferences": CONTENT_PREFERENCES,
        "voice": (
            "witty, funny, sarcastic, conversational, sharp, practical, confident, and human; "
            "entertaining without sacrificing credibility"
        ),
        "humor_style": (
            "Use heavy sarcasm, exaggeration, and playful snark about common marketing headaches. "
            "Keep humor inclusive, never hateful or forced."
        ),
        "requirements": [
            "Use only facts and claims supported by the supplied topic. Do not invent statistics, quotes, customer stories, or case studies.",
            "Make the writing genuinely entertaining: add natural humor, relatable examples, and a little personality while keeping the advice useful and credible. Do not turn every sentence into a joke.",
            "Write scroll-stopping hooks. Open with a surprising insight, relatable pain point, bold but defensible observation, curiosity gap, or witty line. Avoid generic openings and empty clickbait.",
            "LinkedIn: the first line must work as a strong standalone hook. Follow with short, easy-to-scan paragraphs, practical takeaways, and a natural question or discussion CTA. Include 3-5 relevant hashtags.",
            "LinkedIn body: write 3 to 5 short paragraphs, each one complete sentence or two. Never end a sentence mid-way. Total length under 900 characters so it fits the poster card.",
            "LinkedIn highlight: include a 'highlight' field under linkedin containing 2-4 exact consecutive words from linkedin.hook to accent in emerald green on the poster.",
            "Headlines: slide 1 headline and linkedin.hook must be at most 12 words and must not end with an ellipsis or be cut off.",
            "Do not reuse the source article's own images, logos, or branded graphics.",
            "Do not write hooks that imply personal suffering or fake experience ('Remember when...', 'our professional suffering'). Use the audience's real problem stated plainly.",
            "Instagram caption: lead with an engaging hook, maintain a playful conversational tone, and end with a specific comment, save, or share prompt. Include 3-5 relevant hashtags.",
            "Instagram carousel must contain exactly four slides, with a clear narrative: punchy news-style cover hook (slide 1), key insight & context (slide 2), practical action steps (slide 3), and memorable takeaway + engaging CTA (slide 4).",
            "Instagram slide 1 is a viral news-cover slide: write a bold, scroll-stopping headline (7-12 words) designed for ALL-CAPS display, a 'highlight' field containing the exact 2-4 consecutive key words from that headline to highlight in emerald green, and a short 1-sentence 'body' (10-18 words) used for alt-text/context.",
            "Slides 2-4: each slide headline must be concise (ideally under 10 words); body must be readable, specific, and useful (ideally 20-35 words). Include an optional 'highlight' (2-3 exact words from the headline) on each slide. Use occasional witty lines, not jokes on every slide.",
            "Include 'cover_image_prompt' under instagram: a concise visual prompt for a dramatic, high-contrast editorial photo or sleek visual representing the topic for Slide 1's top half, with NO text, NO letters, and NO watermarks.",
            "Avoid repeating the same sentence across slides. Do not use forced puns, stale meme language, offensive humor, emoji overload, fabricated claims, or misleading promises.",
            "Do not sacrifice accuracy or clarity for humor. Keep serious or sensitive topics respectful and restrained.",
            "Return valid JSON only with keys linkedin and instagram. linkedin keys: hook, highlight, body, cta, hashtags. instagram keys: caption, hashtags, cover_image_prompt, slides. Each slide has headline, highlight, and body.",
        ],
        "output_schema": {
            "linkedin": {
                "hook": "string",
                "highlight": "string",
                "body": "string",
                "cta": "string",
                "hashtags": ["string"],
            },
            "instagram": {
                "caption": "string",
                "hashtags": ["string"],
                "cover_image_prompt": "string",
                "slides": [{"headline": "string", "highlight": "string", "body": "string"}],
            },
        },
    }
    if retry_reason:
        payload["retry_note"] = f"Previous output failed validation: {retry_reason}. Fix this and return valid JSON."
    return json.dumps(payload, ensure_ascii=False)


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, min(float(value), 30.0))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            return max(0.0, min((retry_at - datetime.now(retry_at.tzinfo)).total_seconds(), 30.0))
        except (TypeError, ValueError, OverflowError):
            return None


def _gemini_error_message(exc: urllib.error.HTTPError, api_key: str) -> str:
    """Extract only Google's short error message; never print headers or credentials."""
    try:
        payload = json.loads(exc.read().decode("utf-8", errors="replace"))
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        message = error.get("message", "") if isinstance(error, dict) else ""
        status = error.get("status", "") if isinstance(error, dict) else ""
        details = f": {message}" if isinstance(message, str) and message else ""
        if isinstance(status, str) and status:
            details += f" ({status})"
    except (json.JSONDecodeError, UnicodeError, OSError):
        details = ""
    if api_key:
        details = details.replace(api_key, "[REDACTED]")
    return details[:600]


def _decode_json_object(raw: str) -> dict[str, Any]:
    """Parse JSON, tolerating Markdown fences or short prose wrappers."""
    fence = chr(96) * 3
    cleaned = raw.strip().lstrip("\ufeff")
    cleaned = re.sub(r"^\s*" + re.escape(fence) + r"(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*" + re.escape(fence) + r"\s*$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Locate a balanced JSON object without mistaking braces inside strings.
    for start, char in enumerate(cleaned):
        if char != "{":
            continue
        depth, in_string, escaped = 0, False, False
        for end in range(start, len(cleaned)):
            current = cleaned[end]
            if in_string:
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    in_string = False
                continue
            if current == '"':
                in_string = True
            elif current == "{":
                depth += 1
            elif current == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(cleaned[start:end + 1])
                    except json.JSONDecodeError:
                        break
                    if isinstance(parsed, dict):
                        return parsed
                    break
    raise ValueError("Gemini response did not contain a parseable JSON object.")


def _extract_grounding_urls(candidate: dict[str, Any]) -> list[str]:
    """Extract verified https URLs from Gemini Google Search grounding metadata."""
    metadata = candidate.get("groundingMetadata")
    if not isinstance(metadata, dict):
        return []
    chunks = metadata.get("groundingChunks")
    if not isinstance(chunks, list):
        return []
    urls: list[str] = []
    seen: set[str] = set()
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        web = chunk.get("web")
        if not isinstance(web, dict):
            continue
        uri = web.get("uri")
        if isinstance(uri, str) and uri.startswith("https://") and uri not in seen:
            seen.add(uri)
            urls.append(uri)
    return urls


def parse_gemini_response(result: dict[str, Any]) -> dict[str, Any]:
    """Parse only visible response text, excluding Gemini thought parts."""
    candidates = result.get("candidates") if isinstance(result, dict) else None
    if not isinstance(candidates, list) or not candidates:
        feedback = result.get("promptFeedback", {}) if isinstance(result, dict) else {}
        block_reason = feedback.get("blockReason", "unknown") if isinstance(feedback, dict) else "unknown"
        raise ValueError(f"Gemini returned no candidate (blockReason={block_reason}).")

    candidate = candidates[0] if isinstance(candidates[0], dict) else {}
    finish_reason = candidate.get("finishReason", "unknown")
    content = candidate.get("content", {})
    parts = content.get("parts", []) if isinstance(content, dict) else []
    visible_text = [
        part.get("text", "")
        for part in parts
        if isinstance(part, dict)
        and isinstance(part.get("text"), str)
        and not part.get("thought", False)
    ]
    raw = "".join(visible_text).strip()
    if not raw:
        raise ValueError(
            f"Gemini returned no visible text (finishReason={finish_reason}, parts={len(parts)})."
        )
    try:
        parsed = _decode_json_object(raw)
    except ValueError as exc:
        truncation_hint = (
            "; the response may have been cut off by maxOutputTokens"
            if finish_reason == "MAX_TOKENS"
            else ""
        )
        raise ValueError(
            "Gemini response was not valid JSON "
            f"(finishReason={finish_reason}, visible_text_parts={len(visible_text)}, "
            f"text_chars={len(raw)}{truncation_hint})."
        ) from exc

    # Prefer verified grounding URLs when Search grounding returned them.
    grounding_urls = _extract_grounding_urls(candidate)
    if grounding_urls and "source_urls" in parsed and isinstance(parsed["source_urls"], list):
        if not parsed["source_urls"]:
            parsed["source_urls"] = grounding_urls[:3]
    return parsed


def _post_gemini_once(
    api_key: str,
    model: str,
    prompt_text: str,
    *,
    use_search_grounding: bool = False,
) -> dict[str, Any]:
    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + urllib.parse.quote(model, safe="")
        + ":generateContent"
    )
    gen_config: dict[str, Any] = {"temperature": 0.65, "maxOutputTokens": 5000}
    body: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt_text}]}],
        "generationConfig": gen_config,
    }
    if use_search_grounding:
        body["tools"] = [{"google_search": {}}]
    else:
        gen_config["responseMimeType"] = "application/json"

    request = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )

    retryable_statuses = {429, 500, 502, 503, 504}
    max_attempts = 4
    result = None
    for attempt in range(1, max_attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            detail = _gemini_error_message(exc, api_key)
            if exc.code not in retryable_statuses or attempt == max_attempts:
                raise RuntimeError(
                    f"Gemini API returned HTTP {exc.code}{detail}. "
                    f"{'Retries exhausted.' if exc.code in retryable_statuses else 'Request was not retried.'}"
                ) from exc
            delay = _retry_after_seconds(exc.headers.get("Retry-After")) or float(2 ** attempt)
            print(f"Gemini returned HTTP {exc.code}; retrying attempt {attempt + 1}/{max_attempts} in {delay:g}s.")
            time.sleep(delay)
        except (TimeoutError, urllib.error.URLError) as exc:
            if attempt == max_attempts:
                raise RuntimeError(
                    f"Gemini network request failed after {max_attempts} attempts: {type(exc).__name__}."
                ) from exc
            delay = float(2 ** attempt)
            print(
                f"Gemini network error ({type(exc).__name__}); "
                f"retrying attempt {attempt + 1}/{max_attempts} in {delay:g}s."
            )
            time.sleep(delay)

    if result is None:
        raise RuntimeError("Gemini request ended without a response.")
    return parse_gemini_response(result)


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
                    api_key, candidate_model, prompt_text, use_search_grounding=True
                )
            except RuntimeError as exc:
                # If search grounding is unsupported on this model (e.g. HTTP 400),
                # retry without grounding on the same model before falling back.
                if "HTTP 400" in str(exc):
                    print(
                        f"Google Search grounding unavailable for {candidate_model}; "
                        "retrying without grounding."
                    )
                else:
                    last_error = exc
                    print(f"Gemini model {candidate_model} failed ({exc}); trying fallback if configured.")
                    continue
        try:
            return _post_gemini_once(
                api_key, candidate_model, prompt_text, use_search_grounding=False
            )
        except RuntimeError as exc:
            last_error = exc
            print(f"Gemini model {candidate_model} failed ({exc}); trying fallback if configured.")

    assert last_error is not None
    raise last_error


def request_gemini(
    api_key: str,
    model: str,
    topic: dict[str, Any],
    *,
    max_attempts: int = 2,
) -> dict[str, Any]:
    last_error: Exception | None = None
    retry_reason: str | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            raw = _post_gemini(api_key, model, build_prompt(topic, retry_reason=retry_reason))
            return validate_content(raw)
        except ValueError as exc:
            last_error = exc
            retry_reason = str(exc)
            if attempt < max_attempts:
                print(f"Generated content failed validation (attempt {attempt}/{max_attempts}): {exc}; retrying.")
                continue
            raise
    assert last_error is not None
    raise last_error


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


def validate_content(content: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(content, dict):
        raise ValueError("Generated content must be a JSON object.")
    linkedin, instagram = content.get("linkedin"), content.get("instagram")
    if not isinstance(linkedin, dict) or not isinstance(instagram, dict):
        raise ValueError("Generated content must include linkedin and instagram objects.")

    normalized_linkedin: dict[str, Any] = {
        "hook": clean_text(linkedin.get("hook"), "linkedin.hook"),
        "body": clean_text(linkedin.get("body"), "linkedin.body"),
        "cta": clean_text(linkedin.get("cta"), "linkedin.cta"),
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
        "caption": clean_text(instagram.get("caption"), "instagram.caption"),
        "hashtags": normalize_hashtags(instagram.get("hashtags")),
        "slides": normalized_slides,
    }
    cover_prompt = instagram.get("cover_image_prompt")
    if isinstance(cover_prompt, str) and cover_prompt.strip():
        instagram_payload["cover_image_prompt"] = cover_prompt.strip()
    return {"linkedin": normalized_linkedin, "instagram": instagram_payload}


def _load_image_from_bytes(data: bytes) -> Image.Image | None:
    if not data or len(data) > MAX_IMAGE_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data)) as loaded:
            return loaded.convert("RGB")
    except Exception:
        return None


def generate_cover_image_gemini(api_key: str, prompt: str) -> Image.Image | None:
    """Try Gemini native image generation or Imagen for a Slide 1 editorial cover visual."""
    if not api_key or not prompt:
        return None
    configured = os.getenv("GEMINI_IMAGE_MODEL", "").strip()
    models = [m for m in [configured, "gemini-2.5-flash-image", "imagen-3.0-generate-002"] if m]
    seen: set[str] = set()
    ordered_models = [m for m in models if not (m in seen or seen.add(m))]

    full_prompt = (
        f"{prompt.strip()}. High-contrast editorial photojournalism style, moody dark studio lighting, "
        "dramatic composition, clean focal subject in the upper center, dark vignette edges, "
        "strictly no text, no words, no logos, no watermarks."
    )

    for model_name in ordered_models:
        try:
            if model_name.startswith("imagen-"):
                endpoint = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    + urllib.parse.quote(model_name, safe="")
                    + ":predict"
                )
                body = {
                    "instances": [{"prompt": full_prompt}],
                    "parameters": {"sampleCount": 1, "aspectRatio": "4:3"},
                }
            else:
                endpoint = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    + urllib.parse.quote(model_name, safe="")
                    + ":generateContent"
                )
                body = {
                    "contents": [{"role": "user", "parts": [{"text": full_prompt}]}],
                    "generationConfig": {"responseModalities": ["IMAGE"]},
                }

            req = urllib.request.Request(
                endpoint,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as response:
                payload = json.loads(response.read().decode("utf-8"))

            if model_name.startswith("imagen-"):
                preds = payload.get("predictions") or []
                b64 = preds[0].get("bytesBase64Encoded") if preds and isinstance(preds[0], dict) else None
                if isinstance(b64, str) and b64:
                    img = _load_image_from_bytes(base64.b64decode(b64))
                    if img is not None:
                        print(f"Generated Slide 1 cover image via {model_name}.")
                        return img
            else:
                candidates = payload.get("candidates") or []
                for cand in candidates:
                    parts = (cand.get("content") or {}).get("parts") or []
                    for part in parts:
                        inline = part.get("inlineData") or part.get("inline_data")
                        if isinstance(inline, dict) and isinstance(inline.get("data"), str):
                            img = _load_image_from_bytes(base64.b64decode(inline["data"]))
                            if img is not None:
                                print(f"Generated Slide 1 cover image via {model_name}.")
                                return img
        except urllib.error.HTTPError as exc:
            detail = _gemini_error_message(exc, api_key)
            print(f"Cover image generation skipped for {model_name}: HTTP {exc.code}{detail}")
        except Exception as exc:
            print(f"Cover image generation skipped for {model_name}: {type(exc).__name__}")
    return None


def fetch_cover_image(topic: dict, image_prompt: str = "", api_key: str = "") -> Image.Image | None:
    """Try Gemini AI cover image; fall back to dark editorial gradient."""
    prompt = (image_prompt or "").strip() or (
        f"Editorial visual representing: {topic.get('title', 'digital marketing and AI technology')}"
    )
    img = generate_cover_image_gemini(api_key, prompt)
    if img is None:
        print("Cover image: using dark gradient fallback.")
    return img


def font(size: int, bold: bool = False, condensed: bool = False):
    if condensed and bold:
        candidates = [
            "/usr/share/fonts/truetype/liberation2/LiberationSansNarrow-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "C:/Windows/Fonts/impact.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
        ]
    elif bold:
        candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
        ]
    else:
        candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
        ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    try:
        font_name = "arialbd.ttf" if bold else "arial.ttf"
        return ImageFont.truetype(font_name, size=size)
    except OSError:
        pass
    return ImageFont.load_default()


def find_highlight_span(words: list[str], highlight: str | None) -> tuple[int, int] | None:
    """Return inclusive (start, end) word indices to color in emerald green."""
    if not words:
        return None
    norm = [re.sub(r"[^A-Z0-9]", "", w.upper()) for w in words]
    if isinstance(highlight, str) and highlight.strip():
        h_words = [re.sub(r"[^A-Z0-9]", "", w.upper()) for w in highlight.split()]
        h_words = [w for w in h_words if w]
        if h_words and len(h_words) <= len(norm):
            for i in range(len(norm) - len(h_words) + 1):
                if norm[i:i + len(h_words)] == h_words:
                    return (i, i + len(h_words) - 1)
    # Fallback: highlight a punchy 2-3 word span near the middle of the headline.
    if len(words) >= 4:
        span_len = 3 if len(words) >= 7 else 2
        start = max(1, (len(words) - span_len) // 2)
        return (start, min(len(words) - 1, start + span_len - 1))
    if len(words) >= 2:
        return (len(words) - 1, len(words) - 1)
    return None


def draw_highlighted_headline(
    draw: ImageDraw.ImageDraw,
    headline: str,
    highlight: str | None,
    *,
    y_start: int,
    max_width: int,
    selected_font,
    normal_fill: str,
    accent_fill: str,
    centered: bool = True,
    x_left: int = 0,
    line_gap: int = 12,
    max_lines: int = 4,
) -> int:
    """Render an uppercase bold headline with inline emerald-green keyword highlighting."""
    words = headline.strip().upper().split()
    if not words:
        return y_start
    span = find_highlight_span(words, highlight)

    lines: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    for idx, word in enumerate(words):
        candidate_text = " ".join(w for _, w in current + [(idx, word)])
        if current and draw.textbbox((0, 0), candidate_text, font=selected_font)[2] > max_width:
            lines.append(current)
            current = [(idx, word)]
        else:
            current.append((idx, word))
    if current:
        lines.append(current)

    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last_idx, last_word = lines[-1][-1]
        lines[-1][-1] = (last_idx, last_word.rstrip(".,;:!?"))

    bbox = selected_font.getbbox("AG")
    line_height = (bbox[3] - bbox[1]) + line_gap
    space_w = draw.textbbox((0, 0), " ", font=selected_font)[2]

    y = y_start
    for line in lines:
        full_text = " ".join(w for _, w in line)
        line_w = draw.textbbox((0, 0), full_text, font=selected_font)[2]
        x = (WIDTH - line_w) // 2 if centered else x_left
        for pos, (word_idx, word) in enumerate(line):
            fill = accent_fill if (span and span[0] <= word_idx <= span[1]) else normal_fill
            draw.text((x, y), word, font=selected_font, fill=fill)
            word_w = draw.textbbox((0, 0), word, font=selected_font)[2]
            x += word_w + (space_w if pos < len(line) - 1 else 0)
        y += line_height
    return y


def _fit_cover_image(image: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Center-crop and resize image to fill (target_w, target_h) without distortion."""
    src_w, src_h = image.size
    scale = max(target_w / src_w, target_h / src_h)
    new_w = max(target_w, int(round(src_w * scale)))
    new_h = max(target_h, int(round(src_h * scale)))
    resized = image.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = max(0, int((new_h - target_h) * 0.25))
    return resized.crop((left, top, left + target_w, top + target_h))


def _apply_cover_backdrop(canvas: Image.Image, cover_image: Image.Image | None) -> None:
    """Place cover photo (or dark editorial glow fallback) in top 60% fading cleanly into pure black."""
    cover_h = 800
    if cover_image is not None:
        fitted = _fit_cover_image(cover_image, WIDTH, cover_h)
        canvas.paste(fitted, (0, 0))
    else:
        overlay = Image.new("RGBA", (WIDTH, cover_h), (8, 12, 16, 255))
        odraw = ImageDraw.Draw(overlay)
        for radius, alpha in ((480, 20), (360, 26), (240, 32), (140, 36)):
            odraw.ellipse(
                (WIDTH // 2 - radius, 250 - radius, WIDTH // 2 + radius, 250 + radius),
                fill=(16, 232, 147, alpha),
            )
        for gx in range(90, WIDTH, 90):
            odraw.line((gx, 0, gx, cover_h), fill=(255, 255, 255, 10), width=1)
        for gy in range(90, cover_h, 90):
            odraw.line((0, gy, WIDTH, gy), fill=(255, 255, 255, 10), width=1)
        canvas.paste(overlay.convert("RGB"), (0, 0))

    fade = Image.new("RGBA", (WIDTH, cover_h), (0, 0, 0, 0))
    fdraw = ImageDraw.Draw(fade)
    fade_start = 340
    fade_end = 755
    for y in range(fade_start, cover_h):
        if y >= fade_end:
            alpha = 255
        else:
            t = (y - fade_start) / float(fade_end - fade_start)
            alpha = int(255 * (t ** 1.6))
        fdraw.line((0, y, WIDTH, y), fill=(0, 0, 0, alpha))
    top_region = canvas.crop((0, 0, WIDTH, cover_h)).convert("RGBA")
    blended = Image.alpha_composite(top_region, fade)
    canvas.paste(blended.convert("RGB"), (0, 0))


def wrap_by_pixels(draw, value: str, selected_font, max_width: int) -> list[str]:
    words = value.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and draw.textbbox((0, 0), candidate, font=selected_font)[2] > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def draw_wrapped(
    draw,
    value: str,
    xy: tuple[int, int],
    selected_font,
    fill: str,
    max_width: int,
    line_gap: int = 18,
    max_lines: int | None = None,
    end_on_sentence: bool = False,
    max_y: int | None = None,
) -> int:
    x, y = xy
    lines = wrap_by_pixels(draw, value, selected_font, max_width)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        if end_on_sentence:
            text = " ".join(lines).strip()
            match = list(re.finditer(r"[.!?](?:[\"')\]]+)?(?=\s|$)", text))
            if match:
                trimmed = text[:match[-1].end()].strip()
                if trimmed:
                    text = trimmed
            lines = wrap_by_pixels(draw, text, selected_font, max_width)[:max_lines] or lines[:max_lines]
        else:
            last = lines[-1]
            while last and draw.textbbox((0, 0), last + "…", font=selected_font)[2] > max_width:
                last = last[:-1]
            lines[-1] = last.rstrip() + "…"
    bbox = selected_font.getbbox("Ag")
    line_height = bbox[3] - bbox[1] + line_gap
    if max_y is not None:
        fitted: list[str] = []
        cursor = y
        for line in lines:
            if cursor + (bbox[3] - bbox[1]) > max_y:
                break
            fitted.append(line)
            cursor += line_height
        lines = fitted
    for line in lines:
        draw.text((x, y), line, font=selected_font, fill=fill)
        y += line_height
    return y


def render_slide(
    slide: dict,
    index: int,
    topic_title: str,
    output: Path,
    pillar: str = "",
    cover_image: Image.Image | None = None,
) -> None:
    theme = NEWS_THEME
    image = Image.new("RGB", (WIDTH, HEIGHT), theme["bg"])
    draw = ImageDraw.Draw(image)

    category_text = (pillar or "").strip().upper() or "AI & DIGITAL GROWTH"

    if index == 1:
        _apply_cover_backdrop(image, cover_image)
        draw = ImageDraw.Draw(image)

        pill_font = font(18, True)
        pill_text = category_text[:34]
        pb = draw.textbbox((0, 0), pill_text, font=pill_font)
        pw = (pb[2] - pb[0]) + 36
        draw.rounded_rectangle((64, 56, 64 + pw, 98), radius=14, fill="#0D1117", outline=theme["outline"], width=1)
        draw.text((82, 67), pill_text, font=pill_font, fill=theme["accent"])

        divider_y = 752
        draw.line((72, divider_y, WIDTH - 72, divider_y), fill=theme["divider"], width=2)

        headline_text = slide["headline"].strip()
        highlight_text = slide.get("highlight")
        word_count = len(headline_text.split())
        headline_size = 70 if word_count <= 9 else (62 if word_count <= 13 else 54)
        headline_font = font(headline_size, bold=True, condensed=True)

        draw_highlighted_headline(
            draw,
            headline_text,
            highlight_text,
            y_start=798,
            max_width=940,
            selected_font=headline_font,
            normal_fill=theme["hero_title"],
            accent_fill=theme["accent"],
            centered=True,
            line_gap=14,
            max_lines=4,
        )

        cue_font = font(22, True)
        cue_text = "SWIPE FOR MORE"
        cb = draw.textbbox((0, 0), cue_text, font=cue_font)
        cue_w = cb[2] - cb[0]
        draw.text(((WIDTH - cue_w) // 2, 1240), cue_text, font=cue_font, fill="#FFFFFF")
    else:
        draw.rounded_rectangle((48, 48, WIDTH - 48, HEIGHT - 48), radius=30, outline=theme["outline"], width=2)
        draw.rounded_rectangle(
            (96, 206, WIDTH - 96, 1188),
            radius=26,
            fill=theme["card_body"],
            outline=theme["outline"],
            width=1,
        )

        step_label = "TAKEAWAY" if index == 4 else f"POINT 0{index - 1}"
        step_font = font(18, True)
        sb = draw.textbbox((0, 0), step_label, font=step_font)
        sw = (sb[2] - sb[0]) + 34
        draw.rounded_rectangle((148, 266, 148 + sw, 308), radius=12, fill=theme["accent"])
        draw.text((165, 277), step_label, font=step_font, fill=theme["accent_text"])

        headline_font = font(56, bold=True, condensed=True)
        y = draw_highlighted_headline(
            draw,
            slide["headline"],
            slide.get("highlight"),
            y_start=352,
            max_width=780,
            selected_font=headline_font,
            normal_fill=theme["title"],
            accent_fill=theme["accent"],
            centered=False,
            x_left=148,
            line_gap=14,
            max_lines=4,
        )

        bar_y = max(y + 28, 520)
        draw.rounded_rectangle((148, bar_y, 244, bar_y + 6), radius=3, fill=theme["accent"])

        body_font = font(36)
        draw_wrapped(
            draw,
            slide["body"],
            (148, bar_y + 42),
            body_font,
            theme["body"],
            780,
            line_gap=20,
            max_lines=9,
        )

        footer_cue = "SAVE & SHARE THIS POST" if index == 4 else "SWIPE FOR MORE →"
        draw.text((148, 1112), footer_cue, font=font(20, True), fill=theme["accent"])

    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, format="PNG", optimize=True)


def render_linkedin_poster(
    headline: str,
    body: str,
    topic_title: str,
    output: Path,
    pillar: str = "",
    cover_image: Image.Image | None = None,
    highlight: str | None = None,
) -> None:
    """Render a dedicated, authoritative 1080x1350 portrait poster for LinkedIn."""
    theme = NEWS_THEME
    image = Image.new("RGB", (WIDTH, HEIGHT), theme["bg"])
    draw = ImageDraw.Draw(image)

    category_text = (pillar or "").strip().upper() or "AI & DIGITAL STRATEGY"

    _apply_cover_backdrop(image, cover_image)
    draw = ImageDraw.Draw(image)

    pill_font = font(18, True)
    pill_text = category_text[:34]
    pb = draw.textbbox((0, 0), pill_text, font=pill_font)
    pw = (pb[2] - pb[0]) + 36
    draw.rounded_rectangle((64, 56, 64 + pw, 98), radius=14, fill="#0D1117", outline=theme["outline"], width=1)
    draw.text((82, 67), pill_text, font=pill_font, fill=theme["accent"])

    divider_y = 680
    draw.line((72, divider_y, WIDTH - 72, divider_y), fill=theme["divider"], width=2)

    headline_text = headline.strip()
    word_count = len(headline_text.split())
    base_size = 64 if word_count <= 9 else (56 if word_count <= 13 else 48)
    headline_font = font(base_size, bold=True, condensed=True)
    for size in range(base_size, 39, -2):
        candidate_font = font(size, bold=True, condensed=True)
        lines = wrap_by_pixels(draw, headline_text.upper(), candidate_font, 936)
        headline_font = candidate_font
        if len(lines) <= 3:
            break

    y = draw_highlighted_headline(
        draw,
        headline_text,
        highlight,
        y_start=724,
        max_width=936,
        selected_font=headline_font,
        normal_fill=theme["hero_title"],
        accent_fill=theme["accent"],
        centered=False,
        x_left=72,
        line_gap=12,
        max_lines=3,
    )

    bar_y = max(y + 24, 880)
    draw.rounded_rectangle((72, bar_y, 168, bar_y + 5), radius=3, fill=theme["accent"])

    card_top = bar_y + 22
    card_bottom = 1220
    draw.rounded_rectangle(
        (72, card_top, WIDTH - 72, card_bottom),
        radius=20,
        fill=theme["card_body"],
        outline=theme["outline"],
        width=1,
    )

    body_clean = body.strip()
    body_top = card_top + 32
    body_bottom_limit = card_bottom - 28
    max_lines = 7
    body_font_size = 34
    body_font = font(body_font_size)
    body_line_gap = 18
    for size in (34, 28, 24, 20, 18, 16):
        candidate_font = font(size)
        line_gap = 18 if size >= 30 else (14 if size >= 26 else (12 if size >= 22 else 10))
        bbox = candidate_font.getbbox("Ag")
        line_height = bbox[3] - bbox[1] + line_gap
        available = max(1, int((body_bottom_limit - body_top) / line_height))
        max_lines = min(7, available)
        lines = wrap_by_pixels(draw, body_clean, candidate_font, 864)
        body_font, body_font_size, body_line_gap = candidate_font, size, line_gap
        if len(lines) <= max_lines:
            break
    print(f"LinkedIn poster body font size: {body_font_size}, max_lines: {max_lines}")

    draw_wrapped(
        draw,
        body_clean,
        (108, body_top),
        body_font,
        theme["body"],
        max_width=864,
        line_gap=body_line_gap,
        max_lines=max_lines,
        end_on_sentence=True,
        max_y=body_bottom_limit,
    )

    footer_y = card_bottom + 24
    footer_font = font(20, True)
    draw.text((72, footer_y), "STRATEGY BREAKDOWN", font=footer_font, fill=theme["accent"])

    brand_text = os.getenv("POSTER_BRAND_TEXT", "").strip() or "JAYARAJ T | PERSPECTIVE"
    if brand_text.lower() != "none":
        bb = draw.textbbox((0, 0), brand_text, font=footer_font)
        draw.text((WIDTH - 72 - (bb[2] - bb[0]), footer_y), brand_text, font=footer_font, fill=theme["muted"])

    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, format="PNG", optimize=True)


def render_carousel(
    slides: list[dict],
    topic_title: str,
    pillar: str = "",
    cover_image: Image.Image | None = None,
) -> list[str]:
    CAROUSEL_DIR.mkdir(parents=True, exist_ok=True)
    for stale in CAROUSEL_DIR.glob("slide_*.png"):
        stale.unlink(missing_ok=True)
    paths = []
    for index, slide in enumerate(slides, 1):
        path = CAROUSEL_DIR / f"slide_{index:02d}.png"
        render_slide(
            slide,
            index,
            topic_title,
            path,
            pillar,
            cover_image=cover_image if index == 1 else None,
        )
        paths.append(path.relative_to(ROOT).as_posix())
    return paths


def demo_content(topic: dict) -> dict[str, Any]:
    title = topic.get("title", "A better way to think about digital marketing")
    angle = topic.get("suggested_angle", "Focus on useful strategy rather than output volume.")
    hook = topic.get("hook", "More content does not automatically create more impact.")
    takeaways = topic.get("key_takeaways", [])
    point1 = takeaways[0] if len(takeaways) > 0 else angle
    point2 = takeaways[1] if len(takeaways) > 1 else "A clear point of view makes information more useful."
    return {
        "linkedin": {
            "hook": hook,
            "highlight": "automatically create",
            "body": f"{angle}\n\n{point1}\n\n{point2}",
            "cta": "What would you add to this perspective?",
            "hashtags": ["DigitalMarketing", "MarketingStrategy", "BusinessGrowth"],
        },
        "instagram": {
            "caption": f"{title}\n\n{angle}\n\nSave this carousel and share your perspective in the comments.",
            "hashtags": ["DigitalMarketing", "MarketingTips", "BusinessStrategy"],
            "slides": [
                {"headline": title, "highlight": "digital marketing", "body": hook},
                {"headline": "The real challenge", "body": point1},
                {"headline": "Make it practical", "body": point2},
                {
                    "headline": "The takeaway",
                    "body": "What is one change you will make to your approach? Save this post and share your answer in the comments.",
                },
            ],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate LinkedIn copy and a four-slide Instagram carousel.")
    parser.add_argument("--dry-run", action="store_true", help="Use deterministic sample copy; do not call Gemini.")
    args = parser.parse_args()

    history = load_json(CONTENT_HISTORY_FILE, [])
    if not isinstance(history, list):
        raise ValueError("Publishing content history must be a JSON array.")
    ledger = load_json(LEDGER_FILE, {}) if LEDGER_FILE.exists() else {}

    if args.dry_run:
        topic = {
            "content_pillar": "Digital marketing and SEO",
            "title": "A better way to think about digital marketing",
            "why_now": "Teams are publishing more than ever, but attention still rewards clarity and usefulness.",
            "key_takeaways": [
                "Focus on useful strategy rather than output volume.",
                "A clear point of view makes information more useful.",
            ],
            "suggested_angle": "Focus on useful strategy rather than output volume.",
            "hook": "More content does not automatically create more impact.",
            "caveats": "Adapt the advice to your audience, offer, and channel.",
            "source_urls": [],
        }
        content = validate_content(demo_content(topic))
        model_used = "deterministic-dry-run"
        api_key = ""
    else:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        model = os.getenv("GEMINI_MODEL", "").strip()
        if not api_key or not model:
            raise ValueError("Missing GitHub Secrets: GEMINI_API_KEY and/or GEMINI_MODEL.")
        topic = select_topic(history, api_key, model, ledger=ledger)
        content = request_gemini(api_key, model, topic)
        model_used = model

    slides = content["instagram"]["slides"]
    cover_image = (
        None
        if args.dry_run
        else fetch_cover_image(topic, content["instagram"].get("cover_image_prompt", ""), api_key=api_key)
    )
    image_paths = render_carousel(
        slides,
        topic.get("title", ""),
        topic.get("content_pillar", ""),
        cover_image=cover_image,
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
        "source_topic": topic,
        "model": model_used,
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
            "status": "generated_not_published",
        })
        save_json(CONTENT_HISTORY_FILE, history[-300:])

    print("Content generation completed.")
    print(f"Topic: {topic.get('title', '')}")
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
