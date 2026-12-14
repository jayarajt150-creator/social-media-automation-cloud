"""Stock photo, Wikimedia/Openverse (commercial-safe), brand logo, and Gemini image sourcing."""
from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from PIL import Image

from .config import (
    BRAND_VISUAL_REGISTRY,
    MAX_IMAGE_BYTES,
    MEME_PILLAR,
    PHOTO_USER_AGENT,
    PILLAR_FALLBACK_QUERIES,
)
from .gemini import _gemini_error_message


def _load_image_from_bytes(data: bytes) -> Image.Image | None:
    if not data or len(data) > MAX_IMAGE_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data)) as loaded:
            img = loaded.convert("RGB")
            if img.width < 500 or img.height < 350:
                return None
            return img
    except Exception:
        return None


def _download_photo_url(url: str, timeout: int = 15) -> Image.Image | None:
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": PHOTO_USER_AGENT, "Accept": "image/*,*/*"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ctype and not ("image/" in ctype or "octet-stream" in ctype):
                return None
            if "svg" in ctype:
                return None
            data = resp.read(MAX_IMAGE_BYTES + 1)
        return _load_image_from_bytes(data)
    except Exception:
        return None


def _clean_photo_query(query: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", query or "")
    stop = {"the", "and", "for", "with", "that", "this", "from", "about", "into", "your", "how", "why", "once"}
    filtered = [w for w in words if len(w) > 2 and w.lower() not in stop]
    return " ".join((filtered or words)[:4])


def fetch_unsplash_image(query: str) -> Image.Image | None:
    """Fetch a studio-grade portrait photograph from Unsplash when UNSPLASH_ACCESS_KEY is configured."""
    api_key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
    if not api_key or not query:
        return None
    params = urllib.parse.urlencode({
        "query": query,
        "per_page": 8,
        "orientation": "portrait",
        "content_filter": "high",
    })
    url = f"https://api.unsplash.com/search/photos?{params}"
    try:
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Client-ID {api_key}",
                "Accept-Version": "v1",
                "User-Agent": PHOTO_USER_AGENT,
            },
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        for photo in payload.get("results") or []:
            urls = photo.get("urls") if isinstance(photo, dict) else None
            src = (urls or {}).get("regular") or (urls or {}).get("full")
            img = _download_photo_url(src)
            if img is not None:
                print(f"Fetched real background photo from Unsplash for query: {query!r}")
                return img
    except Exception as exc:
        print(f"Unsplash photo search skipped ({type(exc).__name__}).")
    return None


def fetch_pixabay_image(query: str) -> Image.Image | None:
    """Fetch a high-resolution photograph from Pixabay when PIXABAY_API_KEY is configured."""
    api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not api_key or not query:
        return None
    params = urllib.parse.urlencode({
        "key": api_key,
        "q": query,
        "image_type": "photo",
        "safesearch": "true",
        "per_page": 8,
    })
    url = f"https://pixabay.com/api/?{params}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": PHOTO_USER_AGENT})
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        for hit in payload.get("hits") or []:
            if not isinstance(hit, dict):
                continue
            w = int(hit.get("imageWidth") or hit.get("webformatWidth") or 0)
            h = int(hit.get("imageHeight") or hit.get("webformatHeight") or 0)
            if (w and w < 650) or (h and h < 450):
                continue
            src = hit.get("largeImageURL") or hit.get("webformatURL")
            img = _download_photo_url(src)
            if img is not None:
                print(f"Fetched real background photo from Pixabay for query: {query!r}")
                return img
    except Exception as exc:
        print(f"Pixabay photo search skipped ({type(exc).__name__}).")
    return None


def fetch_pexels_image(query: str) -> Image.Image | None:
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not api_key or not query:
        return None
    url = (
        "https://api.pexels.com/v1/search?per_page=8&orientation=portrait&query="
        + urllib.parse.quote(query)
    )
    try:
        req = urllib.request.Request(
            url, headers={"Authorization": api_key, "User-Agent": PHOTO_USER_AGENT}
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        for photo in payload.get("photos") or []:
            src = (photo.get("src") or {}).get("large2x") or (photo.get("src") or {}).get("large")
            img = _download_photo_url(src)
            if img is not None:
                print(f"Fetched real background photo from Pexels for query: {query!r}")
                return img
    except Exception as exc:
        print(f"Pexels photo search skipped ({type(exc).__name__}).")
    return None


def fetch_wikipedia_image(query: str) -> Image.Image | None:
    """Fetch the iconic lead real photograph from Wikipedia articles matching the topic."""
    if not query:
        return None
    params = urllib.parse.urlencode({
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrlimit": "6",
        "prop": "pageimages",
        "piprop": "thumbnail",
        "pithumbsize": "1280",
        "format": "json",
    })
    url = f"https://en.wikipedia.org/w/api.php?{params}"
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": PHOTO_USER_AGENT, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        pages = list(((payload.get("query") or {}).get("pages") or {}).values())
        pages.sort(key=lambda item: int(item.get("index", 999)))
        query_tokens = {
            w.lower() for w in re.findall(r"[A-Za-z0-9]+", query)
            if len(w) > 2
            and w.lower() not in {
                "the", "and", "for", "two", "cute", "funny", "weird", "huge",
                "giant", "real", "boring", "crazy", "wild", "secret", "hidden",
                "best", "free", "new", "top", "turn", "any", "into", "using",
            }
        }
        for page in pages:
            page_title = str(page.get("title") or "").lower()
            if query_tokens and not any(tok in page_title or tok.rstrip("s") in page_title for tok in query_tokens):
                continue
            thumb = page.get("thumbnail")
            if not isinstance(thumb, dict):
                continue
            img_url = thumb.get("source")
            if not isinstance(img_url, str) or not img_url.startswith("https://"):
                continue
            lower_url = img_url.lower()
            if any(
                bad in lower_url
                for bad in (".svg", "flag_of_", "map_", "_map.", "logo", "coat_of_arms", "diagram", "chart", "deceased")
            ):
                continue
            w = int(thumb.get("width") or 0)
            h = int(thumb.get("height") or 0)
            if w < 600 or h < 420:
                continue
            ratio = w / float(h)
            if not (0.45 <= ratio <= 2.2):
                continue
            img = _download_photo_url(img_url)
            if img is not None:
                print(f"Fetched real background photo from Wikipedia ({page.get('title', '')}) for query: {query!r}")
                return img
    except Exception as exc:
        print(f"Wikipedia photo search skipped for {query!r} ({type(exc).__name__}).")
    return None


def _is_restricted_license(value: Any) -> bool:
    """Return True when a license string disallows commercial use or derivative overlays (NC/ND)."""
    if not isinstance(value, str) or not value.strip():
        return False
    lowered = value.strip().lower()
    if any(marker in lowered for marker in ("non-commercial", "noncommercial", "no derivatives", "noderivatives")):
        return True
    tokens = set(re.findall(r"[a-z0-9]+", lowered))
    return bool(tokens & {"nc", "nd"})


def fetch_openverse_image(query: str) -> Image.Image | None:
    """Fetch a commercial- and modification-safe photograph from Openverse (no API key needed)."""
    if not query:
        return None
    params = urllib.parse.urlencode({
        "q": query,
        "category": "photograph",
        "license_type": "commercial,modification",
        "page_size": 15,
    })
    url = f"https://api.openverse.org/v1/images/?{params}"
    query_tokens = {w.lower() for w in re.findall(r"[A-Za-z0-9]+", query) if len(w) > 2}
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": PHOTO_USER_AGENT, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        results = payload.get("results") or []
        scored: list[tuple[int, str]] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            if _is_restricted_license(item.get("license")):
                continue
            img_url = item.get("url")
            if not isinstance(img_url, str) or not img_url.startswith("https://"):
                continue
            lower_url = img_url.lower()
            if any(ext in lower_url for ext in (".svg", ".gif", ".tif", ".tiff")):
                continue
            w = int(item.get("width") or 0)
            h = int(item.get("height") or 0)
            if w < 650 or h < 450:
                continue
            ratio = w / float(h)
            if not (0.45 <= ratio <= 2.3):
                continue
            title_text = str(item.get("title") or "").lower()
            tag_text = " ".join(
                str(t.get("name", "")).lower() for t in (item.get("tags") or []) if isinstance(t, dict)
            )
            meta = f"{title_text} {tag_text}"
            matches = sum(1 for tok in query_tokens if tok in meta)
            if any(bad in meta for bad in ("train", "railway", "locomotive", "diagram", "screenshot")) and not (
                query_tokens & {"train", "railway", "subway", "locomotive"}
            ):
                continue
            if query_tokens and meta.strip() and matches == 0:
                continue
            scored.append((matches, img_url))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        for _score, img_url in scored[:6]:
            img = _download_photo_url(img_url)
            if img is not None:
                print(f"Fetched real background photo from Openverse for query: {query!r}")
                return img
    except Exception as exc:
        print(f"Openverse photo search skipped for {query!r} ({type(exc).__name__}).")
    return None


def _wikimedia_extmetadata_is_restricted(extmetadata: Any) -> bool:
    if not isinstance(extmetadata, dict):
        return False
    non_free = str((extmetadata.get("NonFree") or {}).get("value", "")).strip().lower()
    if non_free in {"true", "1", "yes"}:
        return True
    for field in ("LicenseShortName", "UsageTerms", "License"):
        val = (extmetadata.get(field) or {}).get("value")
        if _is_restricted_license(val):
            return True
    return False


def fetch_wikimedia_image(query: str) -> Image.Image | None:
    """Fetch a commercial-safe editorial photograph from Wikimedia Commons (no API key needed)."""
    if not query:
        return None
    params = urllib.parse.urlencode({
        "action": "query",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrsearch": f"filetype:bitmap {query}",
        "gsrlimit": "10",
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": "1280",
        "format": "json",
    })
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": PHOTO_USER_AGENT, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        pages = (payload.get("query") or {}).get("pages") or {}
        candidates = []
        for page in pages.values():
            infos = page.get("imageinfo") or []
            if not infos or not isinstance(infos[0], dict):
                continue
            info = infos[0]
            if _wikimedia_extmetadata_is_restricted(info.get("extmetadata")):
                continue
            mime = (info.get("mime") or "").lower()
            if mime not in {"image/jpeg", "image/png", "image/webp"}:
                continue
            w = int(info.get("width") or 0)
            h = int(info.get("height") or 0)
            if w < 700 or h < 450:
                continue
            ratio = w / float(h)
            if not (0.45 <= ratio <= 2.3):
                continue
            candidate_url = info.get("thumburl") or info.get("url")
            if isinstance(candidate_url, str) and candidate_url.startswith("https://"):
                candidates.append(candidate_url)
        for img_url in candidates[:6]:
            img = _download_photo_url(img_url)
            if img is not None:
                print(f"Fetched real background photo from Wikimedia Commons for query: {query!r}")
                return img
    except Exception as exc:
        print(f"Wikimedia photo search skipped for {query!r} ({type(exc).__name__}).")
    return None


def generate_cover_image_gemini(api_key: str, prompt: str) -> Image.Image | None:
    """Optional Gemini native image generation / Imagen when GEMINI_IMAGE_MODEL is configured."""
    if not api_key or not prompt:
        return None
    configured = os.getenv("GEMINI_IMAGE_MODEL", "").strip()
    if not configured:
        return None

    full_prompt = (
        f"{prompt.strip()}. High-contrast editorial photojournalism style, dramatic lighting, "
        "clean focal subject, strictly no text, no words, no logos, no watermarks."
    )
    try:
        if configured.startswith("imagen-"):
            endpoint = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                + urllib.parse.quote(configured, safe="")
                + ":predict"
            )
            body = {
                "instances": [{"prompt": full_prompt}],
                "parameters": {"sampleCount": 1, "aspectRatio": "3:4"},
            }
        else:
            endpoint = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                + urllib.parse.quote(configured, safe="")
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

        if configured.startswith("imagen-"):
            preds = payload.get("predictions") or []
            b64 = preds[0].get("bytesBase64Encoded") if preds and isinstance(preds[0], dict) else None
            if isinstance(b64, str) and b64:
                img = _load_image_from_bytes(base64.b64decode(b64))
                if img is not None:
                    print(f"Generated cover image via {configured}.")
                    return img
        else:
            for cand in payload.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if isinstance(inline, dict) and isinstance(inline.get("data"), str):
                        img = _load_image_from_bytes(base64.b64decode(inline["data"]))
                        if img is not None:
                            print(f"Generated cover image via {configured}.")
                            return img
    except urllib.error.HTTPError as exc:
        detail = _gemini_error_message(exc, api_key)
        print(f"Gemini cover image skipped for {configured}: HTTP {exc.code}{detail}")
    except Exception as exc:
        print(f"Gemini cover image skipped for {configured}: {type(exc).__name__}")
    return None


def _match_brand_entry(text: str) -> dict[str, Any] | None:
    lowered = (text or "").casefold()
    if not lowered.strip():
        return None
    for entry in BRAND_VISUAL_REGISTRY:
        for kw in entry["keywords"]:
            if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", lowered):
                return entry
    return None


def resolve_brand_visual_context(topic: dict, headline: str = "") -> dict[str, Any]:
    """Resolve featured person portrait name, brand logo file/domain, and circular badge background."""
    explicit_brand = str(topic.get("brand_name") or "").strip() if isinstance(topic, dict) else ""
    explicit_person = str(topic.get("featured_person") or "").strip() if isinstance(topic, dict) else ""
    title = str(topic.get("title") or "").strip() if isinstance(topic, dict) else ""

    matched = _match_brand_entry(explicit_brand) or _match_brand_entry(f"{title} {headline}")
    if matched:
        return {
            "brand_name": explicit_brand or matched["brand_name"],
            "person": explicit_person or matched["person"],
            "wikimedia_logo": matched["wikimedia_logo"],
            "domain": matched["domain"],
            "badge_bg": matched["badge_bg"],
        }
    return {
        "brand_name": explicit_brand,
        "person": explicit_person,
        "wikimedia_logo": "",
        "domain": "",
        "badge_bg": (255, 255, 255),
    }


def _download_logo_rgba(url: str, timeout: int = 12) -> Image.Image | None:
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": PHOTO_USER_AGENT, "Accept": "image/png,image/webp,image/*,*/*"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ctype and not ("image/" in ctype or "octet-stream" in ctype):
                return None
            if "svg" in ctype:
                return None
            data = resp.read(MAX_IMAGE_BYTES + 1)
        if not data or len(data) > MAX_IMAGE_BYTES:
            return None
        with Image.open(io.BytesIO(data)) as loaded:
            rgba = loaded.convert("RGBA")
            if rgba.width < 48 or rgba.height < 48:
                return None
            return rgba
    except Exception:
        return None


def fetch_person_portrait(person_name: str) -> Image.Image | None:
    """Fetch a high-resolution real portrait of the featured person from Wikipedia / Wikimedia Commons."""
    clean_name = (person_name or "").strip()
    if not clean_name:
        return None
    try:
        params = urllib.parse.urlencode({
            "action": "query",
            "titles": clean_name,
            "redirects": "1",
            "prop": "pageimages",
            "piprop": "thumbnail",
            "pithumbsize": "1280",
            "format": "json",
        })
        req = urllib.request.Request(
            f"https://en.wikipedia.org/w/api.php?{params}",
            headers={"User-Agent": PHOTO_USER_AGENT, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        pages = list(((payload.get("query") or {}).get("pages") or {}).values())
        for page in pages:
            thumb = page.get("thumbnail") if isinstance(page, dict) else None
            if not isinstance(thumb, dict):
                continue
            img_url = thumb.get("source")
            w = int(thumb.get("width") or 0)
            h = int(thumb.get("height") or 0)
            if (
                isinstance(img_url, str)
                and img_url.startswith("https://")
                and w >= 600
                and h >= 450
                and not any(bad in img_url.lower() for bad in (".svg", "logo", "flag_of_", "map_"))
            ):
                img = _download_photo_url(img_url)
                if img is not None:
                    print(f"Fetched real portrait from Wikipedia for {clean_name!r}")
                    return img
    except Exception as exc:
        print(f"Wikipedia portrait lookup skipped for {clean_name!r} ({type(exc).__name__}).")

    img = fetch_wikimedia_image(clean_name)
    if img is not None:
        print(f"Fetched real portrait from Wikimedia Commons for {clean_name!r}")
    return img


def fetch_brand_logo(
    brand_ctx: dict[str, Any],
    *,
    download_logo_fn: Callable[[str], Image.Image | None] | None = None,
) -> Image.Image | None:
    """Fetch a crisp RGBA brand icon/logo from Wikimedia Commons (SVG->PNG) or Google s2 favicon."""
    downloader = download_logo_fn or _download_logo_rgba
    wiki_file = str(brand_ctx.get("wikimedia_logo") or "").strip()
    domain = str(brand_ctx.get("domain") or "").strip()
    label = str(brand_ctx.get("brand_name") or domain or "brand")

    if wiki_file:
        try:
            params = urllib.parse.urlencode({
                "action": "query",
                "titles": wiki_file,
                "redirects": "1",
                "prop": "imageinfo",
                "iiprop": "url|mime",
                "iiurlwidth": "512",
                "format": "json",
            })
            req = urllib.request.Request(
                f"https://commons.wikimedia.org/w/api.php?{params}",
                headers={"User-Agent": PHOTO_USER_AGENT, "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            pages = list(((payload.get("query") or {}).get("pages") or {}).values())
            for page in pages:
                infos = page.get("imageinfo") if isinstance(page, dict) else None
                if not infos or not isinstance(infos[0], dict):
                    continue
                thumb_url = infos[0].get("thumburl") or infos[0].get("url")
                logo = downloader(str(thumb_url or ""))
                if logo is not None:
                    print(f"Fetched brand logo from Wikimedia Commons for {label!r}")
                    return logo
        except Exception as exc:
            print(f"Wikimedia brand logo lookup skipped for {label!r} ({type(exc).__name__}).")

    if domain and wiki_file:
        logo = downloader(f"https://www.google.com/s2/favicons?domain={urllib.parse.quote(domain)}&sz=256")
        if logo is not None:
            print(f"Fetched brand logo via domain icon for {domain!r}")
            return logo
    return None


def story_featured_person(topic: dict, headline: str = "") -> str:
    """Return the featured person only when the story itself names them."""
    name = str(topic.get("featured_person") or "").strip() if isinstance(topic, dict) else ""
    if not name:
        return ""
    text = " ".join([
        str(topic.get("title") or ""),
        str(topic.get("hook") or ""),
        headline or "",
    ]).casefold()
    return name if name.casefold() in text else ""


def cover_person_for(topic: dict, headline: str = "") -> str:
    """Person used for the cover photo. Memes never use a real person's photo."""
    if isinstance(topic, dict) and topic.get("content_pillar", "").strip().upper() == MEME_PILLAR:
        return ""
    return story_featured_person(topic, headline)


def fetch_cover_image(
    topic: dict,
    image_prompt: str = "",
    api_key: str = "",
    search_query: str = "",
    person_name: str = "",
    *,
    format_category_badge_fn: Callable[..., str] | None = None,
    portrait_fn: Callable[[str], Image.Image | None] | None = None,
    unsplash_fn: Callable[[str], Image.Image | None] | None = None,
    pixabay_fn: Callable[[str], Image.Image | None] | None = None,
    pexels_fn: Callable[[str], Image.Image | None] | None = None,
    gemini_image_fn: Callable[[str, str], Image.Image | None] | None = None,
    openverse_fn: Callable[[str], Image.Image | None] | None = None,
    wikimedia_fn: Callable[[str], Image.Image | None] | None = None,
    wikipedia_fn: Callable[[str], Image.Image | None] | None = None,
) -> Image.Image | None:
    """Fetch a real high-resolution photograph or generated cover matching the person or story."""
    portrait_fetcher = portrait_fn or fetch_person_portrait
    unsplash = unsplash_fn or fetch_unsplash_image
    pixabay = pixabay_fn or fetch_pixabay_image
    pexels = pexels_fn or fetch_pexels_image
    gemini_image = gemini_image_fn or generate_cover_image_gemini
    openverse = openverse_fn or fetch_openverse_image
    wikimedia = wikimedia_fn or fetch_wikimedia_image
    wikipedia = wikipedia_fn or fetch_wikipedia_image

    resolved_person = (person_name or "").strip()
    if resolved_person:
        portrait = portrait_fetcher(resolved_person)
        if portrait is not None:
            return portrait

    queries: list[str] = []
    for raw in (
        search_query,
        topic.get("image_search_query", "") if isinstance(topic, dict) else "",
    ):
        cleaned = _clean_photo_query(str(raw or ""))
        if cleaned and cleaned not in queries:
            queries.append(cleaned)
        words = cleaned.split()
        if len(words) >= 3:
            core = " ".join(words[:2])
            if core and core not in queries:
                queries.append(core)

    pillar = topic.get("content_pillar", "") if isinstance(topic, dict) else ""
    if format_category_badge_fn is not None:
        pillar_badge = format_category_badge_fn(str(pillar or ""), fallback="")
    else:
        pillar_badge = str(pillar or "").split(":", 1)[0].strip().upper()
    pillar_fallback = PILLAR_FALLBACK_QUERIES.get(pillar_badge, "dramatic night city neon")
    if not queries:
        queries.append(pillar_fallback)

    # 1-3: Curated API-key stock engines first
    for fetcher in (unsplash, pixabay, pexels):
        for q in queries[:2]:
            img = fetcher(q)
            if img is not None:
                return img

    # 4: Explicit Gemini / Imagen cover generation takes priority ahead of keyless stock/Commons
    if api_key and image_prompt and os.getenv("GEMINI_IMAGE_MODEL", "").strip():
        img = gemini_image(api_key, image_prompt)
        if img is not None:
            return img

    # 5-6: Commercial-safe keyless Openverse & Wikimedia Commons
    for fetcher in (openverse, wikimedia):
        for q in queries[:2]:
            img = fetcher(q)
            if img is not None:
                return img

    # 7: Wikipedia PageImages on search_query only (never raw topic title)
    for q in queries[:2]:
        img = wikipedia(q)
        if img is not None:
            return img

    # 8: Category-matched visual fallback queries across curated stock & Openverse
    fallback_queries = [pillar_fallback, "neon studio lighting", "dramatic night city"]
    for fq in fallback_queries:
        for fetcher in (unsplash, pixabay, pexels, openverse):
            img = fetcher(fq)
            if img is not None:
                return img

    print("Cover photo unavailable; falling back to dark editorial backdrop.")
    return None
