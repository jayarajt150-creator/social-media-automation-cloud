"""Shared configuration, content pillars, brand registry, and theme definitions."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PUBLISHING_DIR = ROOT / "data" / "publishing"
CONTENT_FILE = PUBLISHING_DIR / "latest_content.json"
CONTENT_HISTORY_FILE = PUBLISHING_DIR / "content_history.json"
LEDGER_FILE = PUBLISHING_DIR / "publishing_ledger.json"
POST_ARCHIVE_FILE = PUBLISHING_DIR / "post_archive.json"
CAROUSEL_DIR = PUBLISHING_DIR / "carousel"
FONTS_DIR = ROOT / "assets" / "fonts"

WIDTH, HEIGHT = 1080, 1350
MAX_IMAGE_BYTES = 10 * 1024 * 1024
PHOTO_USER_AGENT = (
    "SocialMediaAutomation/2.0 "
    "(https://github.com/jayarajt150-creator/social-media-automation-cloud)"
)

CONTENT_PREFERENCES = [
    "AI NEWS: Verified, sourced news about NVIDIA, Anthropic/Claude, OpenAI/ChatGPT, Google Gemini, Microsoft, and Meta: launches, partnerships, policy moves, and public business decisions",
    "AI RELEASES: New AI models, features, and tools with exact product names, release dates, and what actually changed",
    "CHIPS & COMPUTE: GPUs, data centres, chip supply, and infrastructure deals in the AI industry, with real figures and named sources",
    "BOARDROOM WATCH: Publicly confirmed leadership changes, board decisions, and shareholder actions at AI and tech companies, reported by named outlets",
    "AI HOW-TO: Practical, step-by-step AI features and workflows readers can try today, with exact menu paths or prompts",
    "AI BY THE NUMBERS: One striking, sourced statistic from the AI industry and what it means",
    "AI MEMES: Text-based tech memes built on a relatable industry dilemma. Generic or unnamed people only; never a real person's name, face, or quote in the punchline",
]

MEME_PILLAR = "AI MEMES"
MEME_PREFERENCE = CONTENT_PREFERENCES[-1]
NEWS_PREFERENCES = CONTENT_PREFERENCES[:-1]

# Legacy default fallback when CONTENT_MODE env var is unset.
MEME_ONLY = True
VALID_CONTENT_MODES = ("meme", "news", "auto")


def get_content_mode(*, meme_only_fallback: bool = True) -> str:
    """Resolve active content mode from CONTENT_MODE env var or MEME_ONLY fallback."""
    raw = os.getenv("CONTENT_MODE", "").strip().lower()
    if not raw:
        return "meme" if meme_only_fallback else "auto"
    if raw not in VALID_CONTENT_MODES:
        raise ValueError(
            f"Unsupported CONTENT_MODE '{raw}'. Choose one of: {', '.join(VALID_CONTENT_MODES)}."
        )
    return raw


TOP_PRIORITY_PILLARS = CONTENT_PREFERENCES[:1]
HIGH_PRIORITY_PILLARS = CONTENT_PREFERENCES[:4]

# Badge labels are derived from each pillar's name, so they always match CONTENT_PREFERENCES.
PILLAR_BADGE_LABELS: dict[str, str] = {}
for _pref in CONTENT_PREFERENCES:
    _name = _pref.split(":", 1)[0].strip()
    PILLAR_BADGE_LABELS[_pref.casefold()] = _name
    PILLAR_BADGE_LABELS[_name.casefold()] = _name

PILLAR_FOOTER_TAGS = {
    "AI NEWS": "BREAKING IN AI",
    "AI RELEASES": "NEW THIS WEEK",
    "CHIPS & COMPUTE": "THE HARDWARE STORY",
    "BOARDROOM WATCH": "BOARDROOM WATCH",
    "AI HOW-TO": "TRY THIS",
    "AI BY THE NUMBERS": "THE NUMBERS",
    "AI MEMES": "TOO RELATABLE",
}

PILLAR_FALLBACK_QUERIES = {
    "AI NEWS": "modern data center server racks dark",
    "AI RELEASES": "futuristic ai workspace neon dark",
    "CHIPS & COMPUTE": "gpu circuit board macro dark",
    "BOARDROOM WATCH": "corporate conference room dark moody",
    "AI HOW-TO": "laptop workspace neon dark",
    "AI BY THE NUMBERS": "abstract data visualization dark green",
    "AI MEMES": "abstract tech desk dark neon",
}

LIVE_RSS_FEEDS = (
    ("OpenAI News", "https://openai.com/news/rss.xml"),
    ("Google AI Blog", "https://blog.google/technology/ai/rss/"),
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("TechCrunch", "https://techcrunch.com/feed/"),
    ("The Verge", "https://www.theverge.com/rss/index.xml"),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index"),
)

TOP_AI_KEYWORDS = (
    "claude",
    "anthropic",
    "openai",
    "chatgpt",
    "gemini",
    "nvidia",
    "jensen huang",
)

# A story must mention at least one of these (as whole words) to be considered on-niche.
NICHE_KEYWORDS = TOP_AI_KEYWORDS + (
    "ai",
    "artificial intelligence",
    "llm",
    "gpu",
    "gpus",
    "chip",
    "chips",
    "chipmaker",
    "data center",
    "data centers",
    "microsoft",
    "copilot",
    "meta",
    "llama",
    "xai",
    "grok",
)

# Stories built on a real person's private life, relationships, or sexuality are never generated.
BANNED_TOPIC_TERMS = (
    "affair",
    "affairs",
    "mistress",
    "mistresses",
    "cheating",
    "cheated",
    "intimate",
    "relationship with",
    "sex",
    "sexual",
    "nude",
    "nudity",
    "dating",
    "girlfriend",
    "boyfriend",
    "sleeping with",
    "hookup",
)

# Blunt absolute claims that a news summary cannot support. Hedged verbs ("could slow") are required by the prompt.
BANNED_OVERCLAIM_PHRASES = (
    "completely stopped",
    "completely stops",
    "stopped all",
    "stops all",
    "wipes out",
    "eliminates all",
    "ends all",
    "guaranteed to",
    "100% effective",
    "fully stops",
)

BANNED_SLOP_PHRASES = (
    "fever dream",
    "absolute caveman",
    "peak laziness",
    "simulation is broken",
    "final boss",
    "aliens fly",
    "game-changer",
    "game changer",
    "buckle up",
    "welcome to the",
    "i am completely here for it",
    "thank me later",
    "mind-blowing",
    "mind blown",
    "like a secret agent",
    "feel like a hacker",
    "you won't believe",
    "insane",
    "bombshell",
    "unbelievable",
    "shocking",
)

PRACTICAL_PILLARS = {"AI HOW-TO"}

BRAND_VISUAL_REGISTRY = (
    {
        "keywords": ("claude", "anthropic"),
        "brand_name": "Claude",
        "person": "Dario Amodei",
        "wikimedia_logo": "File:Claude AI symbol.svg",
        "domain": "claude.ai",
        "badge_bg": (250, 246, 240),
    },
    {
        "keywords": ("openai", "chatgpt"),
        "brand_name": "OpenAI",
        "person": "Sam Altman",
        "wikimedia_logo": "File:ChatGPT-Logo.svg",
        "domain": "openai.com",
        "badge_bg": (255, 255, 255),
    },
    {
        "keywords": ("gemini", "google"),
        "brand_name": "Google Gemini",
        "person": "Sundar Pichai",
        "wikimedia_logo": "File:Google Gemini icon 2025.svg",
        "domain": "gemini.google.com",
        "badge_bg": (238, 244, 255),
    },
    {
        "keywords": ("nvidia",),
        "brand_name": "NVIDIA",
        "person": "Jensen Huang",
        "wikimedia_logo": "File:Nvidia logo.svg",
        "domain": "nvidia.com",
        "badge_bg": (118, 185, 0),
    },
    {
        "keywords": ("microsoft", "copilot"),
        "brand_name": "Microsoft",
        "person": "Satya Nadella",
        "wikimedia_logo": "File:Microsoft_logo.svg",
        "domain": "microsoft.com",
        "badge_bg": (255, 255, 255),
    },
    {
        "keywords": ("meta", "llama"),
        "brand_name": "Meta",
        "person": "Mark Zuckerberg",
        "wikimedia_logo": "File:Meta_Platforms_Inc._logo_(cropped).svg",
        "domain": "meta.com",
        "badge_bg": (255, 255, 255),
    },
    {
        "keywords": ("xai", "grok"),
        "brand_name": "xAI",
        "person": "Elon Musk",
        "wikimedia_logo": "File:XAI_Logo.svg",
        "domain": "x.ai",
        "badge_bg": (255, 255, 255),
    },
)

_OFF_BRAND_FEED_TERMS = (
    "killed",
    "murder",
    "dead",
    "violent",
    "violence",
    "threat",
    "threats",
    "self-harm",
    "suicide",
    "abuse",
    "child safety",
    "extremism",
    "harassment",
    "safety intervention",
    "safety interventions",
    "obituary",
    "who is hiring",
    "affair",
    "affairs",
    "mistress",
    "mistresses",
    "cheating",
    "sexual",
    "nude",
)

# One visual system for the whole niche: near-black background, mint accent, bold white headline.
EDITORIAL_THEMES = [
    {
        "name": "emerald_editorial",
        "layout": "magazine_hero",
        "bg": "#06080A",
        "bg_rgb": (6, 8, 10),
        "card_rgba": (10, 14, 18, 212),
        "card_body": "#0C1117",
        "outline": "#26323D",
        "accent": "#10E893",
        "accent_rgb": (16, 232, 147),
        "secondary_rgb": (14, 165, 233),
        "accent_text": "#04140D",
        "title": "#FFFFFF",
        "body": "#F1F5F9",
        "muted": "#CBD5E1",
        "footer_tag": "AI NEWS",
    },
]

NEWS_THEME = EDITORIAL_THEMES[0]


def get_theme(topic_title: str = "", day_seed: str | None = None) -> dict[str, Any]:
    """Return the single AI-news visual theme (kept as a function so callers are unchanged)."""
    _ = (topic_title, day_seed)
    return NEWS_THEME
