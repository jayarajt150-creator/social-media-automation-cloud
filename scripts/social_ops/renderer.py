"""Editorial visual renderer for 1080x1350 Instagram carousel slides and LinkedIn posters."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .config import (
    CAROUSEL_DIR,
    FONTS_DIR,
    HEIGHT,
    PILLAR_BADGE_LABELS,
    PILLAR_FOOTER_TAGS,
    PRACTICAL_PILLARS,
    ROOT,
    WIDTH,
    get_theme,
)


def font(size: int, bold: bool = False, condensed: bool = False):
    """Load bundled open-source TTF fonts first for identical cross-platform rendering."""
    if condensed and bold:
        candidates = [
            str(FONTS_DIR / "BarlowCondensed-Bold.ttf"),
            str(FONTS_DIR / "IBMPlexSans-Bold.ttf"),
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
            str(FONTS_DIR / "IBMPlexSans-Bold.ttf"),
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
        ]
    else:
        candidates = [
            str(FONTS_DIR / "IBMPlexSans-Regular.ttf"),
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


def _clean_display_headline(headline: str) -> str:
    text = headline.strip()
    if text.endswith(".") and not text.endswith("..."):
        text = text[:-1].rstrip()
    return text


def find_highlight_span(words: list[str], highlight: str | None) -> tuple[int, int] | None:
    """Return inclusive (start, end) word indices to color in the theme accent."""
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
    shadow: bool = True,
) -> int:
    """Render bold ALL-CAPS magazine typography with subtle drop shadow and accent highlight."""
    words = _clean_display_headline(headline).upper().split()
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
            if shadow:
                draw.text((x + 3, y + 4), word, font=selected_font, fill="#000000")
            draw.text((x, y), word, font=selected_font, fill=fill)
            word_w = draw.textbbox((0, 0), word, font=selected_font)[2]
            x += word_w + (space_w if pos < len(line) - 1 else 0)
        y += line_height
    return y


def _fit_cover_image(
    image: Image.Image,
    target_w: int,
    target_h: int,
    top_bias: float = 0.14,
) -> Image.Image:
    """Center-crop and resize image to fill (target_w, target_h) without distortion or cropping heads."""
    src_w, src_h = image.size
    scale = max(target_w / src_w, target_h / src_h)
    new_w = max(target_w, int(round(src_w * scale)))
    new_h = max(target_h, int(round(src_h * scale)))
    resized = image.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = max(0, min(new_h - target_h, int((new_h - target_h) * top_bias)))
    return resized.crop((left, top, left + target_w, top + target_h))


def _paste_brand_logo_medallion(
    canvas: Image.Image,
    logo_img: Image.Image,
    center: tuple[int, int],
    diameter: int = 260,
    badge_bg: tuple[int, int, int] = (255, 255, 255),
) -> None:
    """Composite a crisp circular brand logo medallion with a white ring and soft drop shadow."""
    cx, cy = center
    pad = 44
    box_size = diameter + pad * 2
    shadow_layer = Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow_layer)
    sdraw.ellipse((pad, pad + 10, pad + diameter, pad + diameter + 10), fill=(0, 0, 0, 140))
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=18))

    ss = diameter * 2
    ring_px = 18
    disc_ss = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    ddraw = ImageDraw.Draw(disc_ss)
    ddraw.ellipse((0, 0, ss - 1, ss - 1), fill=(255, 255, 255, 255))
    ddraw.ellipse((ring_px, ring_px, ss - 1 - ring_px, ss - 1 - ring_px), fill=badge_bg + (255,))
    disc = disc_ss.resize((diameter, diameter), Image.Resampling.LANCZOS)

    logo_rgba = logo_img.convert("RGBA")
    bbox = logo_rgba.getbbox()
    if bbox:
        logo_rgba = logo_rgba.crop(bbox)
    max_icon = int(diameter * 0.62)
    scale = min(max_icon / max(1, logo_rgba.width), max_icon / max(1, logo_rgba.height))
    icon_w = max(1, int(round(logo_rgba.width * scale)))
    icon_h = max(1, int(round(logo_rgba.height * scale)))
    resized_logo = logo_rgba.resize((icon_w, icon_h), Image.Resampling.LANCZOS)
    disc.alpha_composite(resized_logo, ((diameter - icon_w) // 2, (diameter - icon_h) // 2))

    base_rgba = canvas.convert("RGBA")
    base_rgba.alpha_composite(shadow_layer, (cx - box_size // 2, cy - box_size // 2))
    base_rgba.alpha_composite(disc, (cx - diameter // 2, cy - diameter // 2))
    canvas.paste(base_rgba.convert("RGB"), (0, 0))


def _draw_category_pill(
    canvas: Image.Image,
    pillar: str,
    theme: dict[str, Any],
    *,
    xy: tuple[int, int] = (68, 68),
) -> None:
    """Draw a compact frosted dark pill showing the formatted content-pillar badge."""
    badge = format_category_badge(pillar, fallback="")
    if not badge:
        return
    pill_font = font(18, bold=True)
    probe = ImageDraw.Draw(canvas)
    tb = probe.textbbox((0, 0), badge, font=pill_font)
    text_w = tb[2] - tb[0]
    text_h = tb[3] - tb[1]
    x0, y0 = xy
    pill_w = min(380, text_w + 56)
    pill_h = max(42, text_h + 20)
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    odraw.rounded_rectangle(
        (x0, y0, x0 + pill_w, y0 + pill_h),
        radius=pill_h // 2,
        fill=(6, 10, 14, 210),
        outline=theme["accent_rgb"] + (200,),
        width=2,
    )
    dot_r = 5
    dot_cx = x0 + 20
    dot_cy = y0 + pill_h // 2
    odraw.ellipse(
        (dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r),
        fill=theme["accent_rgb"] + (255,),
    )
    text_x = x0 + 36
    text_y = y0 + (pill_h - text_h) // 2 - tb[1]
    odraw.text((text_x, text_y), badge, font=pill_font, fill=(255, 255, 255, 255))
    blended = Image.alpha_composite(canvas.convert("RGBA"), overlay)
    canvas.paste(blended.convert("RGB"), (0, 0))


def _draw_editorial_divider(canvas: Image.Image, y: int) -> None:
    """Draw a thin horizontal editorial rule with a small centered geometric emblem."""
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    cx = WIDTH // 2
    gap = 34
    line_rgba = (255, 255, 255, 95)
    odraw.line((68, y, cx - gap, y), fill=line_rgba, width=2)
    odraw.line((cx + gap, y, WIDTH - 68, y), fill=line_rgba, width=2)
    emblem_rgba = (255, 255, 255, 190)
    odraw.ellipse((cx - 12, y - 12, cx + 12, y + 12), outline=emblem_rgba, width=2)
    odraw.polygon([(cx, y - 8), (cx + 8, y), (cx, y + 8), (cx - 8, y)], outline=emblem_rgba)
    odraw.ellipse((cx - 3, y - 3, cx + 3, y + 3), fill=emblem_rgba)
    blended = Image.alpha_composite(canvas.convert("RGBA"), overlay)
    canvas.paste(blended.convert("RGB"), (0, 0))


def _grade_editorial_photo(photo: Image.Image) -> Image.Image:
    """Apply subtle studio magazine color grading (rich contrast + crisp saturation)."""
    graded = ImageEnhance.Contrast(photo).enhance(1.08)
    graded = ImageEnhance.Color(graded).enhance(1.06)
    graded = ImageEnhance.Brightness(graded).enhance(0.98)
    return graded


def _apply_portrait_stage_backdrop(
    canvas: Image.Image,
    portrait_image: Image.Image,
    theme: dict[str, Any],
    *,
    stage_height: int = HEIGHT,
    shift_x: int = 0,
) -> None:
    """Frame a person portrait full-bleed across the entire slide with head-safe crop and bottom scrim."""
    _ = (stage_height, shift_x)
    _apply_fullbleed_photo_backdrop(
        canvas,
        portrait_image,
        theme,
        dark_start_ratio=0.50,
        scrim_solid_ratio=1.0,
        dark_peak_alpha=195,
        top_bias=0.08,
        top_vignette=False,
    )


def _is_howto_content(pillar: str, headline: str) -> bool:
    badge = format_category_badge(pillar, fallback="")
    if badge not in PRACTICAL_PILLARS:
        return False
    lower = (headline or "").casefold()
    return any(
        tok in lower
        for tok in ("how ", "tip", "trick", "hack", "step", "workflow", "setup", "prompt", "shortcut", "hidden", "secret feature", "free tool")
    )


def _apply_fullbleed_photo_backdrop(
    canvas: Image.Image,
    cover_image: Image.Image | None,
    theme: dict[str, Any],
    *,
    dark_start_ratio: float = 0.50,
    scrim_solid_ratio: float = 1.0,
    dark_peak_alpha: int = 195,
    top_bias: float = 0.14,
    top_vignette: bool = False,
) -> None:
    """Render a full-bleed real photograph with studio color grading and subtle lower headline scrim."""
    bg_rgb = theme["bg_rgb"]
    if cover_image is not None:
        fitted = _grade_editorial_photo(
            _fit_cover_image(cover_image, WIDTH, HEIGHT, top_bias=top_bias)
        )
        base = fitted.convert("RGBA")
    else:
        base = Image.new("RGBA", (WIDTH, HEIGHT), bg_rgb + (255,))
        glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        gdraw.ellipse((WIDTH // 2 - 420, -100, WIDTH // 2 + 420, 620), fill=theme["accent_rgb"] + (75,))
        gdraw.ellipse((-120, 260, 480, 820), fill=theme["secondary_rgb"] + (55,))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=140))
        base = Image.alpha_composite(base, glow)

    scrim = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(scrim)

    if top_vignette:
        top_vignette_h = 240
        for y in range(top_vignette_h):
            t = 1.0 - (y / float(top_vignette_h))
            alpha = int(175 * (t ** 1.4))
            sdraw.line((0, y, WIDTH, y), fill=bg_rgb + (alpha,))

    scrim_start = int(HEIGHT * dark_start_ratio)
    scrim_solid = max(scrim_start + 1, int(HEIGHT * scrim_solid_ratio))
    for y in range(scrim_start, HEIGHT):
        if y >= scrim_solid:
            alpha = dark_peak_alpha
        else:
            t = (y - scrim_start) / float(scrim_solid - scrim_start)
            alpha = int(dark_peak_alpha * (t ** 1.35))
        sdraw.line((0, y, WIDTH, y), fill=bg_rgb + (alpha,))

    blended = Image.alpha_composite(base, scrim)
    canvas.paste(blended.convert("RGB"), (0, 0))


def _apply_blurred_photo_backdrop(
    canvas: Image.Image,
    cover_image: Image.Image | None,
    theme: dict[str, Any],
) -> None:
    """Use a softly blurred, darkened version of the real photo on Slides 2-4 for magazine cohesion."""
    bg_rgb = theme["bg_rgb"]
    if cover_image is not None:
        fitted = _fit_cover_image(cover_image, WIDTH, HEIGHT)
        blurred = fitted.filter(ImageFilter.GaussianBlur(radius=34)).convert("RGBA")
        tint = Image.new("RGBA", (WIDTH, HEIGHT), bg_rgb + (188,))
        blended = Image.alpha_composite(blurred, tint)
        canvas.paste(blended.convert("RGB"), (0, 0))
    else:
        base = Image.new("RGBA", (WIDTH, HEIGHT), bg_rgb + (255,))
        glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        gdraw.ellipse((WIDTH - 460, -140, WIDTH + 120, 420), fill=theme["accent_rgb"] + (45,))
        gdraw.ellipse((-180, HEIGHT - 420, 360, HEIGHT + 120), fill=theme["secondary_rgb"] + (32,))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=140))
        blended = Image.alpha_composite(base, glow)
        canvas.paste(blended.convert("RGB"), (0, 0))


def _paste_glass_card(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    *,
    radius: int,
    fill_rgba: tuple[int, int, int, int],
    outline_rgba: tuple[int, int, int, int],
    outline_width: int = 2,
) -> None:
    """Alpha-composite a sleek frosted dark glass card onto the canvas."""
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)
    ldraw.rounded_rectangle(box, radius=radius, fill=fill_rgba, outline=outline_rgba, width=outline_width)
    blended = Image.alpha_composite(canvas.convert("RGBA"), layer)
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


def wrap_paragraphs(draw, value: str, selected_font, max_width: int) -> list[list[str]]:
    """Wrap text while preserving explicit paragraph breaks (\\n)."""
    raw_paragraphs = [p.strip() for p in re.split(r"\n+", value.strip()) if p.strip()]
    return [wrap_by_pixels(draw, paragraph, selected_font, max_width) for paragraph in raw_paragraphs]


def measure_paragraphs_height(
    paragraphs: list[list[str]],
    selected_font,
    line_gap: int,
    paragraph_gap: int,
) -> int:
    if not paragraphs:
        return 0
    bbox = selected_font.getbbox("Ag")
    glyph_h = bbox[3] - bbox[1]
    line_height = glyph_h + line_gap
    total_lines = sum(len(p) for p in paragraphs)
    if total_lines == 0:
        return 0
    gaps = max(0, len(paragraphs) - 1) * paragraph_gap
    return (total_lines - 1) * line_height + glyph_h + gaps


def draw_wrapped(
    draw,
    value: str,
    xy: tuple[int, int],
    selected_font,
    fill: str,
    max_width: int,
    line_gap: int = 18,
    paragraph_gap: int = 14,
    max_lines: int | None = None,
    end_on_sentence: bool = False,
    max_y: int | None = None,
    centered: bool = False,
) -> int:
    x, y = xy
    paragraphs = wrap_paragraphs(draw, value, selected_font, max_width)
    if not paragraphs:
        return y

    bbox = selected_font.getbbox("Ag")
    glyph_h = bbox[3] - bbox[1]
    line_height = glyph_h + line_gap

    items: list[tuple[str, bool]] = []
    for p_idx, p_lines in enumerate(paragraphs):
        for l_idx, line in enumerate(p_lines):
            items.append((line, p_idx > 0 and l_idx == 0))

    if max_lines is not None and len(items) > max_lines:
        trimmed_items = items[:max_lines]
        if end_on_sentence:
            flat_text = " ".join(line for line, _ in trimmed_items).strip()
            match = list(re.finditer(r"[.!?](?:[\"')\]]+)?(?=\s|$)", flat_text))
            if match:
                trimmed = flat_text[:match[-1].end()].strip()
                if trimmed:
                    flat_text = trimmed
            re_lines = wrap_by_pixels(draw, flat_text, selected_font, max_width)[:max_lines]
            items = [(line, False) for line in re_lines] or trimmed_items
        else:
            last_line, last_flag = trimmed_items[-1]
            while last_line and draw.textbbox((0, 0), last_line + "…", font=selected_font)[2] > max_width:
                last_line = last_line[:-1]
            trimmed_items[-1] = (last_line.rstrip() + "…", last_flag)
            items = trimmed_items

    for line, is_para_start in items:
        if is_para_start:
            y += paragraph_gap
        if max_y is not None and y + glyph_h > max_y:
            break
        draw_x = (WIDTH - draw.textbbox((0, 0), line, font=selected_font)[2]) // 2 if centered else x
        draw.text((draw_x, y), line, font=selected_font, fill=fill)
        y += line_height
    return y


def format_category_badge(pillar: str, fallback: str = "FUN FACT", max_chars: int = 28) -> str:
    """Format a crisp uppercase badge label without ever truncating mid-word."""
    raw = (pillar or "").strip()
    if not raw:
        return fallback
    mapped = PILLAR_BADGE_LABELS.get(raw.casefold()) or PILLAR_BADGE_LABELS.get(
        raw.split(":", 1)[0].strip().casefold()
    )
    if mapped:
        return mapped
    upper = raw.upper()
    if len(upper) <= max_chars:
        return upper
    words = upper.split()
    kept: list[str] = []
    for word in words:
        candidate = " ".join(kept + [word])
        if len(candidate) > max_chars:
            break
        kept.append(word)
    return " ".join(kept) if kept else upper[:max_chars]


def format_footer_tag(pillar: str, theme: dict[str, Any]) -> str:
    """Return a category-aware poster footer tag, falling back to the theme's tag."""
    badge = format_category_badge(pillar, fallback="")
    if badge and badge in PILLAR_FOOTER_TAGS:
        return PILLAR_FOOTER_TAGS[badge]
    return theme.get("footer_tag", "WAIT, REALLY?")


def _brand_text() -> str:
    value = os.getenv("POSTER_BRAND_TEXT", "").strip() or "JAYARAJ T | PERSPECTIVE"
    return "" if value.lower() == "none" else value


def _short_brand_text() -> str:
    full = _brand_text()
    return full.split("|")[0].strip() if full else ""


def render_slide(
    slide: dict,
    index: int,
    topic_title: str,
    output: Path,
    pillar: str = "",
    cover_image: Image.Image | None = None,
    theme: dict[str, Any] | None = None,
    brand_logo: Image.Image | None = None,
    brand_badge_bg: tuple[int, int, int] = (255, 255, 255),
    portrait_stage: bool = False,
) -> None:
    theme = theme or get_theme(topic_title)
    layout = theme.get("layout", "magazine_hero")
    image = Image.new("RGB", (WIDTH, HEIGHT), theme["bg"])

    if index == 1:
        _apply_fullbleed_photo_backdrop(
            image,
            cover_image,
            theme,
            dark_start_ratio=0.50,
            scrim_solid_ratio=1.0,
            dark_peak_alpha=195,
            top_bias=0.08 if portrait_stage else 0.14,
            top_vignette=False,
        )

        if brand_logo is not None:
            medallion_center = (205, 235) if layout == "bold_split" else (WIDTH - 200, 235)
            _paste_brand_logo_medallion(
                image, brand_logo, center=medallion_center, diameter=260, badge_bg=brand_badge_bg
            )

        _draw_category_pill(image, pillar, theme, xy=(68, 68))
        _draw_editorial_divider(image, y=792)
        draw = ImageDraw.Draw(image)

        headline_text = _clean_display_headline(slide["headline"])
        highlight_text = slide.get("highlight")
        headline_font = font(80, bold=True, condensed=True)
        for size in (84, 78, 72, 66, 60, 54):
            candidate_font = font(size, bold=True, condensed=True)
            wrapped_lines = wrap_by_pixels(draw, headline_text.upper(), candidate_font, 944)
            headline_font = candidate_font
            if len(wrapped_lines) <= 4:
                break

        headline_end_y = draw_highlighted_headline(
            draw,
            headline_text,
            highlight_text,
            y_start=826,
            max_width=944,
            selected_font=headline_font,
            normal_fill=theme["title"],
            accent_fill=theme["accent"],
            centered=True,
            line_gap=10,
            max_lines=4,
        )

        # Render Slide 1's one-sentence lead copy cleanly above y=1230 (preserving the scrim zone around y=1260).
        lead_body = str(slide.get("body") or "").strip()
        if lead_body and headline_end_y + 42 < 1230:
            lead_font = font(26)
            draw_wrapped(
                draw,
                lead_body,
                (90, headline_end_y + 18),
                lead_font,
                theme["muted"],
                max_width=900,
                line_gap=10,
                paragraph_gap=8,
                max_lines=2,
                max_y=1230,
                centered=True,
            )

        is_howto = _is_howto_content(pillar, headline_text)
        cue_font = font(18, bold=True)
        cue_text = "SWIPE FOR THE STEPS →" if is_howto else "SWIPE FOR MORE →"
        cb = draw.textbbox((0, 0), cue_text, font=cue_font)
        cue_w = cb[2] - cb[0]
        short_brand = _short_brand_text()
        if short_brand:
            draw.text((68, 1292), short_brand, font=cue_font, fill=theme["muted"])
            draw.text((WIDTH - 68 - cue_w, 1292), cue_text, font=cue_font, fill=theme["accent"])
        else:
            draw.text(((WIDTH - cue_w) // 2, 1292), cue_text, font=cue_font, fill=theme["muted"])
    else:
        _apply_blurred_photo_backdrop(image, cover_image, theme)

        card_top, card_bottom = 108, 1244
        _paste_glass_card(
            image,
            (84, card_top, WIDTH - 84, card_bottom),
            radius=28,
            fill_rgba=theme["card_rgba"],
            outline_rgba=(255, 255, 255, 42),
            outline_width=2,
        )
        draw = ImageDraw.Draw(image)

        draw.rounded_rectangle((140, card_top, 310, card_top + 6), radius=3, fill=theme["accent"])

        is_howto = _is_howto_content(pillar, slide.get("headline", ""))
        step_label = ("HOW TO TRY IT" if is_howto else "THE TAKEAWAY") if index == 4 else f"PART 0{index - 1}"
        step_font = font(18, bold=True)
        sb = draw.textbbox((0, 0), step_label, font=step_font)
        sw = (sb[2] - sb[0]) + 34

        headline_font = font(60, bold=True, condensed=True)
        head_lines = wrap_by_pixels(draw, _clean_display_headline(slide["headline"]).upper(), headline_font, 800)[:4]
        head_bbox = headline_font.getbbox("AG")
        head_block_h = len(head_lines) * ((head_bbox[3] - head_bbox[1]) + 14)

        footer_line_y = 1120
        body_limit_y = footer_line_y - 36
        body_font = font(42)
        body_line_gap = 22
        body_para_gap = 18
        body_height = 0
        max_body_area = max(140, (body_limit_y - (card_top + 48)) - (160 + head_block_h))
        for size, lg, pg in ((42, 22, 20), (38, 20, 18), (34, 18, 16), (30, 16, 14)):
            candidate_font = font(size)
            paragraphs = wrap_paragraphs(draw, slide["body"], candidate_font, 800)
            height_needed = measure_paragraphs_height(paragraphs, candidate_font, lg, pg)
            body_font, body_line_gap, body_para_gap, body_height = candidate_font, lg, pg, height_needed
            if height_needed <= max_body_area:
                break

        total_block_h = 42 + 46 + head_block_h + 24 + 6 + 42 + body_height
        available_block_h = max(0, (body_limit_y - (card_top + 48)))
        start_y = card_top + 48 + max(0, (available_block_h - total_block_h) // 2)

        draw.rounded_rectangle((140, start_y, 140 + sw, start_y + 42), radius=10, fill=theme["accent"])
        draw.text((157, start_y + 11), step_label, font=step_font, fill=theme["accent_text"])

        y = draw_highlighted_headline(
            draw,
            slide["headline"],
            slide.get("highlight"),
            y_start=start_y + 88,
            max_width=800,
            selected_font=headline_font,
            normal_fill=theme["title"],
            accent_fill=theme["accent"],
            centered=False,
            x_left=140,
            line_gap=14,
            max_lines=4,
            shadow=False,
        )

        bar_y = y + 24
        draw.rounded_rectangle((140, bar_y, 240, bar_y + 6), radius=3, fill=theme["accent"])

        body_top = bar_y + 42
        draw_wrapped(
            draw,
            slide["body"],
            (140, body_top),
            body_font,
            theme["body"],
            800,
            line_gap=body_line_gap,
            paragraph_gap=body_para_gap,
            max_y=body_limit_y,
        )

        draw.line((140, footer_line_y, WIDTH - 140, footer_line_y), fill=theme["outline"], width=2)
        footer_cue = "SAVE & SEND TO A FRIEND" if index == 4 else "SWIPE FOR MORE →"
        footer_font = font(20, bold=True)
        draw.text((140, footer_line_y + 36), footer_cue, font=footer_font, fill=theme["accent"])

        short_brand = _short_brand_text()
        if short_brand:
            brand_font = font(18, bold=True)
            bb = draw.textbbox((0, 0), short_brand, font=brand_font)
            draw.text((WIDTH - 140 - (bb[2] - bb[0]), footer_line_y + 38), short_brand, font=brand_font, fill=theme["muted"])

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
    theme: dict[str, Any] | None = None,
    brand_logo: Image.Image | None = None,
    brand_badge_bg: tuple[int, int, int] = (255, 255, 255),
    portrait_stage: bool = False,
) -> None:
    """Render a full-bleed real-photo editorial magazine poster for LinkedIn."""
    theme = theme or get_theme(topic_title)
    layout = theme.get("layout", "magazine_hero")
    image = Image.new("RGB", (WIDTH, HEIGHT), theme["bg"])

    _apply_fullbleed_photo_backdrop(
        image,
        cover_image,
        theme,
        dark_start_ratio=0.48,
        scrim_solid_ratio=1.0,
        dark_peak_alpha=190,
        top_bias=0.08 if portrait_stage else 0.14,
        top_vignette=False,
    )

    if brand_logo is not None:
        _paste_brand_logo_medallion(
            image, brand_logo, center=(WIDTH - 175, 195), diameter=220, badge_bg=brand_badge_bg
        )
    _draw_category_pill(image, pillar, theme, xy=(68, 68))
    _draw_editorial_divider(image, y=566)
    draw = ImageDraw.Draw(image)

    headline_text = _clean_display_headline(headline)
    word_count = len(headline_text.split())
    base_size = 64 if word_count <= 8 else (56 if word_count <= 12 else 48)
    headline_font = font(base_size, bold=True, condensed=True)
    headline_x = 96 if layout == "bold_split" else 68
    headline_max_w = 908 if layout == "bold_split" else 944

    for size in range(base_size, 39, -2):
        candidate_font = font(size, bold=True, condensed=True)
        lines = wrap_by_pixels(draw, headline_text.upper(), candidate_font, headline_max_w)
        headline_font = candidate_font
        if len(lines) <= 3:
            break

    headline_y = 602
    y = draw_highlighted_headline(
        draw,
        headline_text,
        highlight,
        y_start=headline_y,
        max_width=headline_max_w,
        selected_font=headline_font,
        normal_fill=theme["title"],
        accent_fill=theme["accent"],
        centered=False,
        x_left=headline_x,
        line_gap=12,
        max_lines=3,
    )

    if layout == "bold_split":
        draw.rounded_rectangle((68, headline_y + 4, 78, max(y - 10, headline_y + 72)), radius=4, fill=theme["accent"])
        card_top = max(y + 24, 790)
    else:
        bar_y = max(y + 18, 774)
        draw.rounded_rectangle((68, bar_y, 172, bar_y + 5), radius=3, fill=theme["accent"])
        card_top = bar_y + 24

    card_bottom = 1260
    _paste_glass_card(
        image,
        (68, card_top, WIDTH - 68, card_bottom),
        radius=24,
        fill_rgba=theme["card_rgba"],
        outline_rgba=(255, 255, 255, 45),
        outline_width=2,
    )
    draw = ImageDraw.Draw(image)

    body_clean = body.strip()
    inner_top = card_top + 32
    inner_bottom = card_bottom - 30
    available_h = max(60, inner_bottom - inner_top)

    body_font = font(28)
    body_font_size = 28
    body_line_gap = 14
    body_para_gap = 18
    fitted_height = available_h
    max_lines: int | None = None

    for size, lg, pg in (
        (30, 15, 20),
        (28, 14, 18),
        (26, 13, 16),
        (24, 12, 15),
        (22, 11, 14),
        (20, 10, 12),
        (18, 9, 10),
        (16, 8, 9),
    ):
        candidate_font = font(size)
        paragraphs = wrap_paragraphs(draw, body_clean, candidate_font, 872)
        height_needed = measure_paragraphs_height(paragraphs, candidate_font, lg, pg)
        body_font, body_font_size, body_line_gap, body_para_gap = candidate_font, size, lg, pg
        fitted_height = height_needed
        if height_needed <= available_h:
            break
    else:
        bbox = body_font.getbbox("Ag")
        line_h = bbox[3] - bbox[1] + body_line_gap
        max_lines = max(1, int(available_h / line_h))

    extra_space = max(0, available_h - fitted_height)
    text_start_y = inner_top + min(30, extra_space // 3)
    print(f"LinkedIn poster theme: {theme['name']} ({layout}), body font size: {body_font_size}")

    draw_wrapped(
        draw,
        body_clean,
        (104, text_start_y),
        body_font,
        theme["body"],
        max_width=872,
        line_gap=body_line_gap,
        paragraph_gap=body_para_gap,
        max_lines=max_lines,
        end_on_sentence=True,
        max_y=inner_bottom,
    )

    # Editorial footer strip strictly below y=1284 so card overflow checks stay exact.
    footer_font = font(20, bold=True)
    footer_tag = format_footer_tag(pillar, theme)
    if footer_tag:
        draw.text((68, 1294), footer_tag, font=footer_font, fill=theme["accent"])
    brand_label = _brand_text()
    if brand_label:
        bb = draw.textbbox((0, 0), brand_label, font=footer_font)
        draw.text((WIDTH - 68 - (bb[2] - bb[0]), 1294), brand_label, font=footer_font, fill=theme["muted"])

    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, format="PNG", optimize=True)


def render_carousel(
    slides: list[dict],
    topic_title: str,
    pillar: str = "",
    cover_image: Image.Image | None = None,
    theme: dict[str, Any] | None = None,
    brand_logo: Image.Image | None = None,
    brand_badge_bg: tuple[int, int, int] = (255, 255, 255),
    portrait_stage: bool = False,
    *,
    carousel_dir: Path | None = None,
) -> list[str]:
    target_dir = carousel_dir or CAROUSEL_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    for stale in target_dir.glob("slide_*.png"):
        stale.unlink(missing_ok=True)
    resolved_theme = theme or get_theme(topic_title)
    paths = []
    for index, slide in enumerate(slides, 1):
        path = target_dir / f"slide_{index:02d}.png"
        render_slide(
            slide,
            index,
            topic_title,
            path,
            pillar,
            cover_image=cover_image,
            theme=resolved_theme,
            brand_logo=brand_logo if index == 1 else None,
            brand_badge_bg=brand_badge_bg,
            portrait_stage=portrait_stage,
        )
        paths.append(path.relative_to(ROOT).as_posix())
    return paths
