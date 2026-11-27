"""Generate LinkedIn copy and a six-slide Instagram carousel.

This module only generates local files. It has no social publishing or Cloudinary
integration. Use --dry-run for deterministic local rendering without API access.
"""
from __future__ import annotations
import argparse, json, os, re, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import time
from pathlib import Path
from typing import Any
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
RESEARCH_FILE = ROOT / "data" / "research.json"
PUBLISHING_DIR = ROOT / "data" / "publishing"
CONTENT_FILE = PUBLISHING_DIR / "latest_content.json"
CONTENT_HISTORY_FILE = PUBLISHING_DIR / "content_history.json"
CAROUSEL_DIR = PUBLISHING_DIR / "carousel"
WIDTH, HEIGHT = 1080, 1350
BG, INK, MUTED, ACCENT, ACCENT_PALE, WHITE = "#F5F4EF", "#17252D", "#64727A", "#167D78", "#DDECE8", "#FFFFFF"

def load_json(path: Path, default: Any) -> Any:
    if not path.exists(): return default
    return json.loads(path.read_text(encoding="utf-8"))

def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

MAX_RESEARCH_AGE = timedelta(hours=24)
MAX_RESEARCH_FUTURE_SKEW = timedelta(minutes=10)


def validate_research_freshness(
    research: dict,
    *,
    now: datetime | None = None,
    max_age: timedelta = MAX_RESEARCH_AGE,
) -> datetime:
    """Reject missing, incomplete, malformed, or stale research before generation."""
    if not isinstance(research, dict):
        raise ValueError("Research cache must be a JSON object.")
    if research.get("status") != "complete":
        raise ValueError(
            "Research is not marked complete. Publishing is blocked until daily research succeeds."
        )

    raw_timestamp = research.get("generated_at")
    if not isinstance(raw_timestamp, str) or not raw_timestamp.strip():
        raise ValueError("Research cache has no generated_at timestamp; refusing to use it.")

    try:
        generated_at = datetime.fromisoformat(raw_timestamp.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Research generated_at is not a valid ISO-8601 timestamp.") from exc
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise ValueError("Research generated_at must include a timezone offset.")

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Freshness validation requires a timezone-aware current time.")
    generated_at = generated_at.astimezone(timezone.utc)
    current = current.astimezone(timezone.utc)
    age = current - generated_at

    if age < -MAX_RESEARCH_FUTURE_SKEW:
        raise ValueError(
            "Research timestamp is unexpectedly in the future; refusing to generate content."
        )
    if age > max_age:
        age_hours = age.total_seconds() / 3600
        raise ValueError(
            f"Research is stale ({age_hours:.1f} hours old; maximum allowed is "
            f"{max_age.total_seconds() / 3600:.0f} hours). Run daily research successfully "
            "before generating or publishing."
        )

    topics = research.get("topics")
    if not isinstance(topics, list) or not topics:
        raise ValueError("Completed research contains no topics; refusing to generate content.")
    if any(
        not isinstance(topic, dict)
        or not isinstance(topic.get("title"), str)
        or not topic["title"].strip()
        for topic in topics
    ):
        raise ValueError("Completed research contains an invalid topic entry; refusing to generate content.")

    sources = research.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("Research cache contains no source records; refusing to use ungrounded topics.")
    if not isinstance(research.get("candidate_count"), int) or research["candidate_count"] < 1:
        raise ValueError("Research cache has an invalid candidate_count; refusing to use it.")

    return generated_at


def select_topic(research: dict, history: list[dict]) -> dict:
    validate_research_freshness(research)
    topics = research.get("topics", [])
    if not isinstance(topics, list) or not topics: raise ValueError("data/research.json contains no analyzed topics.")
    used = {str(item.get("topic_title", "")).strip().casefold() for item in history}
    for topic in topics:
        title = str(topic.get("title", "")).strip()
        if title and title.casefold() not in used: return topic
    raise ValueError("All current research topics have already been used for content generation.")

def build_prompt(topic: dict) -> str:
    return json.dumps({
        "task": "Create a high-quality social content package for a digital marketer.",
        "source_topic": topic,
        "audience": "business owners, marketers, creators, and professionals interested in practical digital growth",
        "content_preferences": [
            "Digital marketing and SEO",
            "AI tools and automation",
            "Social media marketing",
            "Business growth and entrepreneurship",
            "Personal branding and marketing insights"
        ],
        "voice": "witty, funny, conversational, sharp, practical, confident, and human; entertaining without sacrificing credibility",
        "humor_style": "Use relatable observations, clever comparisons, light sarcasm about common marketing headaches, and memorable punchlines where they fit. Keep humor friendly and inclusive, never insulting or forced.",
        "requirements": [
            "Use only facts and claims supported by the supplied topic. Do not invent statistics, quotes, customer stories, or case studies.",
            "Make the writing genuinely entertaining: add natural humor, relatable examples, and a little personality while keeping the advice useful and credible. Do not turn every sentence into a joke.",
            "Write scroll-stopping hooks. Open with a surprising insight, relatable pain point, bold but defensible observation, curiosity gap, or witty line. Avoid generic openings and empty clickbait.",
            "LinkedIn: the first line must work as a strong standalone hook. Follow with short, easy-to-scan paragraphs, practical takeaways, and a natural question or discussion CTA. Include 3-5 relevant hashtags.",
            "Instagram caption: lead with an engaging hook, maintain a playful conversational tone, and end with a specific comment, save, or share prompt. Include 3-5 relevant hashtags.",
            "Instagram carousel must contain exactly six slides, with a clear narrative: punchy hook, relatable problem, useful insight, practical steps, memorable takeaway, and engaging CTA.",
            "Instagram slide 1 must have the strongest hook in the carousel. Make it concise, curiosity-provoking, and easy to understand at a glance.",
            "Each slide headline must be concise (ideally under 9 words); body must be readable, specific, and useful (ideally 20-35 words). Use occasional witty lines, not jokes on every slide.",
            "Avoid repeating the same sentence across slides. Do not use forced puns, stale meme language, offensive humor, emoji overload, fabricated claims, or misleading promises.",
            "Do not sacrifice accuracy or clarity for humor. Keep serious or sensitive topics respectful and restrained.",
            "Return valid JSON only with keys linkedin and instagram. linkedin keys: hook, body, cta, hashtags. instagram keys: caption, hashtags, slides. Each slide has headline and body."
        ],
        "output_schema": {"linkedin":{"hook":"string","body":"string","cta":"string","hashtags":["string"]},
                          "instagram":{"caption":"string","hashtags":["string"],"slides":[{"headline":"string","body":"string"}]}}
    }, ensure_ascii=False)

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
    except (json.JSONDecodeError, UnicodeError):
        details = ""
    if api_key:
        details = details.replace(api_key, "[REDACTED]")
    return details[:600]


def _decode_json_object(raw: str) -> dict:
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


def parse_gemini_response(result: dict) -> dict:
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
        return _decode_json_object(raw)
    except ValueError as exc:
        truncation_hint = (
            "; the response may have been cut off by maxOutputTokens"
            if finish_reason == "MAX_TOKENS" else ""
        )
        raise ValueError(
            "Gemini response was not valid JSON "
            f"(finishReason={finish_reason}, visible_text_parts={len(visible_text)}, "
            f"text_chars={len(raw)}{truncation_hint})."
        ) from exc


def request_gemini(api_key: str, model: str, topic: dict) -> dict:
    endpoint = "https://generativelanguage.googleapis.com/v1beta/models/" + urllib.parse.quote(model, safe="") + ":generateContent"
    body = {"contents":[{"role":"user","parts":[{"text":build_prompt(topic)}]}],
            "generationConfig":{"responseMimeType":"application/json","temperature":0.65,"maxOutputTokens":5000}}
    request = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type":"application/json","x-goog-api-key":api_key}, method="POST")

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
            print(f"Gemini network error ({type(exc).__name__}); retrying attempt {attempt + 1}/{max_attempts} in {delay:g}s.")
            time.sleep(delay)

    if result is None:
        raise RuntimeError("Gemini request ended without a response.")
    return parse_gemini_response(result)

def clean_text(value: Any, field: str) -> str:
    if not isinstance(value,str) or not value.strip(): raise ValueError(f"Generated field '{field}' must be a non-empty string.")
    return value.strip()

def normalize_hashtags(value: Any) -> list[str]:
    if not isinstance(value,list): raise ValueError("Hashtags must be a list.")
    tags=[]
    for item in value[:5]:
        if isinstance(item,str) and item.strip():
            tag=re.sub(r"[^A-Za-z0-9_]","",item.strip().lstrip("#"))
            if tag: tags.append("#"+tag)
    return tags

def validate_content(content: dict) -> dict:
    if not isinstance(content,dict): raise ValueError("Generated content must be a JSON object.")
    linkedin, instagram = content.get("linkedin"), content.get("instagram")
    if not isinstance(linkedin,dict) or not isinstance(instagram,dict):
        raise ValueError("Generated content must include linkedin and instagram objects.")
    normalized_linkedin={"hook":clean_text(linkedin.get("hook"),"linkedin.hook"),
        "body":clean_text(linkedin.get("body"),"linkedin.body"),
        "cta":clean_text(linkedin.get("cta"),"linkedin.cta"),
        "hashtags":normalize_hashtags(linkedin.get("hashtags"))}
    slides=instagram.get("slides")
    if not isinstance(slides,list) or len(slides)!=6: raise ValueError("Instagram carousel must contain exactly six slides.")
    normalized_slides=[]
    for index,slide in enumerate(slides,1):
        if not isinstance(slide,dict): raise ValueError(f"Instagram slide {index} must be an object.")
        normalized_slides.append({"headline":clean_text(slide.get("headline"),f"instagram.slides[{index}].headline"),
                                  "body":clean_text(slide.get("body"),f"instagram.slides[{index}].body")})
    return {"linkedin":normalized_linkedin,"instagram":{"caption":clean_text(instagram.get("caption"),"instagram.caption"),
            "hashtags":normalize_hashtags(instagram.get("hashtags")),"slides":normalized_slides}}

def font(size: int, bold: bool=False):
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
        ]
    )
    for candidate in candidates:
        if Path(candidate).exists(): return ImageFont.truetype(candidate, size=size)
    try:
        font_name = "arialbd.ttf" if bold else "arial.ttf"
        return ImageFont.truetype(font_name, size=size)
    except OSError:
        pass
    return ImageFont.load_default()

def wrap_by_pixels(draw, value: str, selected_font, max_width: int) -> list[str]:
    words=value.split(); lines=[]; current=""
    for word in words:
        candidate=f"{current} {word}".strip()
        if current and draw.textbbox((0,0),candidate,font=selected_font)[2]>max_width:
            lines.append(current); current=word
        else: current=candidate
    if current: lines.append(current)
    return lines

def draw_wrapped(draw, value: str, xy: tuple[int,int], selected_font, fill: str,
                 max_width: int, line_gap: int=18, max_lines: int|None=None) -> int:
    x,y=xy; lines=wrap_by_pixels(draw,value,selected_font,max_width)
    if max_lines is not None and len(lines)>max_lines:
        lines=lines[:max_lines]; last=lines[-1]
        while last and draw.textbbox((0,0),last+"…",font=selected_font)[2]>max_width: last=last[:-1]
        lines[-1]=last.rstrip()+"…"
    bbox=selected_font.getbbox("Ag"); line_height=bbox[3]-bbox[1]+line_gap
    for line in lines:
        draw.text((x,y),line,font=selected_font,fill=fill); y+=line_height
    return y

def render_slide(slide: dict, index: int, topic_title: str, output: Path) -> None:
    image=Image.new("RGB",(WIDTH,HEIGHT),BG); draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((68,68,1012,1282),radius=34,outline="#D8DDD8",width=2)
    draw.rounded_rectangle((104,112,220,126),radius=7,fill=ACCENT)
    draw.text((104,164),"FIELD NOTES  /  DIGITAL MARKETING",font=font(23,True),fill=MUTED)
    draw.text((104,224),f"{index:02d}  /  06",font=font(25,True),fill=ACCENT)
    if index==1:
        draw.rounded_rectangle((104,320,976,1110),radius=30,fill=INK)
        draw.ellipse((780,360,1040,620),fill=ACCENT); draw.ellipse((858,438,970,550),fill=ACCENT_PALE)
        headline_font=font(66,True); body_font=font(31)
        y=draw_wrapped(draw,slide["headline"],(158,470),headline_font,WHITE,710,16,5)
        draw_wrapped(draw,slide["body"],(160,max(y+35,780)),body_font,"#DDE5E5",690,16,6)
    else:
        draw.rounded_rectangle((104,330,976,1110),radius=30,fill=WHITE)
        draw.text((154,390),"THE BIG IDEA",font=font(22,True),fill=ACCENT)
        headline_font=font(57,True); body_font=font(34)
        y=draw_wrapped(draw,slide["headline"],(154,470),headline_font,INK,760,15,5)
        draw.rounded_rectangle((154,y+30,254,y+40),radius=5,fill=ACCENT)
        draw_wrapped(draw,slide["body"],(154,y+95),body_font,MUTED,760,20,9)
    draw.text((104,1184),"IDEAS THAT MOVE BUSINESS FORWARD",font=font(20,True),fill=MUTED)
    draw.text((902,1180),"J",font=font(34,True),fill=ACCENT)
    output.parent.mkdir(parents=True,exist_ok=True); image.save(output,format="PNG",optimize=True)

def render_carousel(slides: list[dict], topic_title: str) -> list[str]:
    CAROUSEL_DIR.mkdir(parents=True,exist_ok=True); paths=[]
    for index,slide in enumerate(slides,1):
        path=CAROUSEL_DIR/f"slide_{index:02d}.png"
        render_slide(slide,index,topic_title,path); paths.append(str(path.relative_to(ROOT)))
    return paths

def demo_content(topic: dict) -> dict:
    title=topic.get("title","A better way to think about digital marketing")
    angle=topic.get("suggested_angle","Focus on useful strategy rather than output volume.")
    hook=topic.get("hook","More content does not automatically create more impact.")
    takeaways=topic.get("key_takeaways",[])
    point1=takeaways[0] if len(takeaways)>0 else angle
    point2=takeaways[1] if len(takeaways)>1 else "A clear point of view makes information more useful."
    point3=takeaways[2] if len(takeaways)>2 else "Consistency matters when supported by a clear strategy."
    return {"linkedin":{"hook":hook,"body":f"{angle}\n\n{point1}\n\n{point2}\n\nThe practical lesson: make every post earn attention by giving people a useful idea they can apply.",
            "cta":"What would you add to this perspective?","hashtags":["DigitalMarketing","MarketingStrategy","BusinessGrowth"]},
        "instagram":{"caption":f"{title}\n\n{angle}\n\nSave this carousel and share your perspective in the comments.",
            "hashtags":["DigitalMarketing","MarketingTips","BusinessStrategy"],
            "slides":[{"headline":title,"body":hook},{"headline":"The real challenge","body":point1},
                {"headline":"Look beyond volume","body":point2},{"headline":"Make it practical","body":point3},
                {"headline":"The takeaway","body":angle},{"headline":"Your turn","body":"What is one change you will make to your approach? Share your answer and keep the conversation going."}]}}

def main() -> int:
    parser=argparse.ArgumentParser(description="Generate LinkedIn copy and a six-slide Instagram carousel.")
    parser.add_argument("--dry-run",action="store_true",help="Use deterministic sample copy; do not call Gemini.")
    args=parser.parse_args()
    research=load_json(RESEARCH_FILE,{}); history=load_json(CONTENT_HISTORY_FILE,[])
    if not isinstance(history,list): raise ValueError("Publishing content history must be a JSON array.")
    topic=select_topic(research,history)
    if args.dry_run: generated=demo_content(topic); model_used="deterministic-dry-run"
    else:
        api_key=os.getenv("GEMINI_API_KEY","").strip(); model=os.getenv("GEMINI_MODEL","").strip()
        if not api_key or not model: raise ValueError("Missing GitHub Secrets: GEMINI_API_KEY and/or GEMINI_MODEL.")
        generated=request_gemini(api_key,model,topic); model_used=model
    content=validate_content(generated); slides=content["instagram"]["slides"]
    image_paths=render_carousel(slides,topic.get("title",""))
    package={"generated_at":datetime.now(timezone.utc).isoformat(),"status":"generated_not_published",
        "publishing_enabled":False,"source_topic":topic,"model":model_used,"linkedin":content["linkedin"],
        "instagram":{"caption":content["instagram"]["caption"],"hashtags":content["instagram"]["hashtags"],
            "slides":slides,"image_paths":image_paths,"image_dimensions":f"{WIDTH}x{HEIGHT}"},
        "safety":{"published":False,"cloudinary_uploaded":False,
            "note":"Generation only. No social publishing or image upload is performed by this script."}}
    save_json(CONTENT_FILE,package)
    history.append({"generated_at":package["generated_at"],"topic_title":topic.get("title",""),"status":"generated_not_published"})
    save_json(CONTENT_HISTORY_FILE,history[-300:])
    print("Content generation completed."); print(f"Topic: {topic.get('title','')}")
    print("LinkedIn post: generated"); print(f"Instagram slides: {len(image_paths)} at {WIDTH}x{HEIGHT}")
    print(f"Package: {CONTENT_FILE.relative_to(ROOT)}")
    print("Safety: no Cloudinary upload and no social publishing occurred.")
    return 0

if __name__=="__main__":
    try: sys.exit(main())
    except Exception as exc:
        print(f"Content generation failed: {type(exc).__name__}: {exc}"); sys.exit(1)
