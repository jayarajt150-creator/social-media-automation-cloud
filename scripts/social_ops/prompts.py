"""Prompt builders for topic selection and LinkedIn/Instagram copy generation."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from .config import (
    CONTENT_PREFERENCES,
    HIGH_PRIORITY_PILLARS,
    MEME_PILLAR,
    MEME_PREFERENCE,
    NEWS_PREFERENCES,
    TOP_PRIORITY_PILLARS,
)
from .trends import _normalize_pillar_key, pick_preferred_pillars


def _build_meme_topic_prompt(
    history_titles: list[str],
    retry_reason: str | None = None,
    live_signals: list[dict[str, str]] | None = None,
) -> str:
    today_str = datetime.now(timezone.utc).strftime("%B %d, %Y")
    lines = [
        f"Today's date is {today_str}. Every post is a text-based AI and tech meme. Pick ONE relatable dilemma, contrast, or joke from the AI and tech industry that a smart reader will recognise.",
        "You may seed the joke from a recent news item, but confirm its facts from named, reputable sources. Do not use rumours or anonymous posts.",
        "Jokes must target ideas, products, company decisions, and industry trends. Never a real person's appearance, private life, relationships, sexuality, or health. Use generic or unnamed people only.",
        "Set content_pillar to exactly 'AI MEMES'.",
    ]
    if live_signals:
        lines.append(
            "Recent AI and tech headlines you may use as a seed (prefer these when they fit the meme rules, and put the exact https:// article URL in source_urls):"
        )
        for sig in live_signals[:18]:
            lines.append(f"- [{sig.get('source', 'Live')}] {sig.get('title', '')} ({sig.get('url', '')})")
    lines.extend([
        "Do not repeat any previously used title.",
        "Return ONLY a JSON object with keys: content_pillar, title, why_now, key_takeaways, suggested_angle, hook, image_search_query, featured_person, brand_name, brand_domain, source_urls.",
        "featured_person: leave '' for memes. Never name a real person in a meme.",
        "brand_name: the company or product the joke is about (e.g. 'NVIDIA', 'OpenAI', 'Claude'), or '' if none.",
        "brand_domain: official website domain of that brand, or ''.",
        "key_takeaways must be 2 to 4 concrete facts the joke is based on, with real names, dates, and numbers where known.",
        "hook must be a short setup line under 13 words with no fluff and no sensational wording.",
        "image_search_query must describe a non-person object (e.g. 'red button closeup', 'server rack dark', 'laptop screen dark'). Never a person.",
        "source_urls must be a list of at least one specific https:// article or announcement URL (never a bare homepage like https://reuters.com or generic /news hub).",
    ])
    if history_titles:
        lines.append("Previously used titles (do not repeat):")
        for title in history_titles:
            if isinstance(title, str) and title.strip():
                lines.append(f"- {title.strip()}")
    else:
        lines.append("Previously used titles (do not repeat): none")
    if retry_reason:
        lines.append(f"Previous attempt failed validation: {retry_reason}. Fix this and return valid JSON.")
    lines.append("Return valid JSON only.")
    return "\n".join(lines)


def build_topic_prompt(
    history_titles: list[str],
    recent_pillars: list[str] | None = None,
    retry_reason: str | None = None,
    live_signals: list[dict[str, str]] | None = None,
    *,
    mode: str = "meme",
) -> str:
    if mode == "meme":
        return _build_meme_topic_prompt(
            history_titles,
            retry_reason=retry_reason,
            live_signals=live_signals,
        )
    available_preferences = NEWS_PREFERENCES if mode == "news" else CONTENT_PREFERENCES
    spotlight_pillars = pick_preferred_pillars(recent_pillars, mode=mode)
    today_str = datetime.now(timezone.utc).strftime("%B %d, %Y")
    lines = [
        f"Today's date is {today_str}. Pick ONE verified, newsworthy AI or tech story from the last 7 days that a smart reader would want to understand and share.",
        "Use only facts confirmed by named, reputable sources: major news outlets, company blogs, official announcements, or filings. Do not pick rumours, anonymous posts, or claims you cannot source.",
        "NEVER pick a story about a real person's private life, relationships, romance, affairs, sexuality, or health, and nothing sexual, defamatory, or demeaning about anyone. Stick to public business, product, policy, leadership, and technology decisions.",
        "If a viral post or meme is the hook, pick the verified news underneath it and make clear what is confirmed and what is still unconfirmed.",
        "Match the chosen category strictly:",
        "- For AI NEWS (TOP PRIORITY): verified developments at NVIDIA, Anthropic/Claude, OpenAI/ChatGPT, Google Gemini, Microsoft, or Meta.",
        "- For AI RELEASES: a specific model, feature, or tool with its exact name, release date, and what changed.",
        "- For CHIPS & COMPUTE: GPUs, data centres, chip supply, or AI infrastructure deals, with real figures.",
        "- For BOARDROOM WATCH: publicly confirmed leadership changes, board decisions, or shareholder actions at AI and tech companies.",
        "- For AI HOW-TO: a practical AI feature or workflow readers can try today, with exact menu paths or prompts.",
        "- For AI BY THE NUMBERS: one striking, sourced statistic from the AI industry and what it means.",
        "Top-priority category (strongly favour AI NEWS stories):",
    ]
    for pref in TOP_PRIORITY_PILLARS:
        lines.append(f"- [TOP PRIORITY] {pref}")
    lines.append("High-priority categories (favour these next most often):")
    for pref in HIGH_PRIORITY_PILLARS:
        if pref not in TOP_PRIORITY_PILLARS:
            lines.append(f"- [HIGH PRIORITY] {pref}")
    lines.append("Additional categories:")
    for pref in available_preferences:
        if pref not in HIGH_PRIORITY_PILLARS:
            lines.append(f"- {pref}")
    lines.append(
        "Today's spotlight categories (pick one of these for variety, leaning toward TOP PRIORITY / HIGH PRIORITY): "
        + "; ".join(spotlight_pillars)
    )
    if mode == "auto" and any(
        _normalize_pillar_key(p) == _normalize_pillar_key(MEME_PILLAR) for p in spotlight_pillars
    ):
        lines.append(
            "AI MEMES is in today's spotlight: choose AI MEMES for this run. A verified news item may seed the joke, "
            "but the copy must be a meme, not a news summary."
        )
    if live_signals:
        lines.append(
            "Fresh AI and tech headlines from the last few days (prefer one of these if it is verified and on-niche, and put its exact https:// article URL in source_urls):"
        )
        for sig in live_signals[:18]:
            lines.append(f"- [{sig.get('source', 'Live')}] {sig.get('title', '')} ({sig.get('url', '')})")
    if recent_pillars:
        lines.append("Avoid repeating these recently used categories: " + ", ".join(recent_pillars[-4:]))
    lines.extend([
        "Do not repeat any previously used title.",
        "Set content_pillar to the exact category name you chose (e.g. 'AI NEWS', 'AI RELEASES', 'CHIPS & COMPUTE', 'BOARDROOM WATCH', 'AI HOW-TO', or 'AI BY THE NUMBERS').",
        "Return ONLY a JSON object with keys: content_pillar, title, why_now, key_takeaways, suggested_angle, hook, image_search_query, featured_person, brand_name, brand_domain, source_urls.",
        "featured_person: full name of the public executive or official central to the verified story (e.g. 'Jensen Huang', 'Dario Amodei', 'Sam Altman', 'Sundar Pichai'), or '' if none applies. Never a private individual.",
        "brand_name: primary company, model, or product in the story (e.g. 'Claude', 'Anthropic', 'OpenAI', 'ChatGPT', 'Gemini', 'NVIDIA'), or '' if none.",
        "brand_domain: official website domain of that brand/tool (e.g. 'claude.ai', 'openai.com', 'gemini.google.com', 'nvidia.com'), or '' if none.",
        "key_takeaways must be a list of 2 to 4 concrete, sourced facts with real names, dates, and numbers. Mark anything unconfirmed as reported.",
        "hook must be a sharp, factual opening line under 13 words with no fluff and no sensational wording.",
        "image_search_query must be 2 to 4 concrete visual keywords describing the physical subject to photograph (examples: 'data center servers dark', 'gpu circuit board macro', 'conference stage blue light'). Avoid company names, event names, acronyms, or abstract words.",
        "source_urls must be a list of at least one specific https:// article or official announcement URL (never a bare homepage like https://reuters.com or generic /news hub).",
    ])
    if history_titles:
        lines.append("Previously used titles (do not repeat):")
        for title in history_titles:
            if isinstance(title, str) and title.strip():
                lines.append(f"- {title.strip()}")
    else:
        lines.append("Previously used titles (do not repeat): none")
    if retry_reason:
        lines.append(f"Previous attempt failed validation: {retry_reason}. Fix this and return valid JSON.")
    lines.append("Return valid JSON only.")
    return "\n".join(lines)


def build_prompt(
    topic: dict,
    retry_reason: str | None = None,
    *,
    mode: str = "meme",
) -> str:
    is_meme = str(topic.get("content_pillar", "")).strip().upper() == MEME_PILLAR
    if is_meme or mode == "meme":
        preferences = [MEME_PREFERENCE]
    elif mode == "news":
        preferences = NEWS_PREFERENCES
    else:
        preferences = CONTENT_PREFERENCES

    shared_requirements = [
        "ACCURACY FIRST: state only facts supported by source_topic and its source_urls. Mark reported or unconfirmed claims as reported (e.g. 'according to Reuters'). Never invent quotes, numbers, dates, or names.",
        "MATCH THE SOURCE'S STRENGTH: copy the verb and scope the source uses. If the source says a method 'could slow' or 'may disrupt' attacks, write that, not 'stopped' or 'ended'. Never use 'all', 'completely', or 'guaranteed' unless the source says so.",
        "NO REPEATED POINTS: each slide and the LinkedIn body must add new information. Slide 3 must not restate slide 2, and the LinkedIn body must not repeat the slide text word for word.",
        "CLEAR WRITING: use plain, direct sentences that a reader understands on first reading. Avoid awkward stacked modifiers such as 'tricked automated AI-driven cyberattacks'.",
        "Never write about a real person's private life, relationships, romance, sexuality, or health. Keep to public business, product, policy, and technology decisions.",
        "WRITE WITH SUBSTANCE: never use cringe or hype filler such as 'game-changer', 'buckle up', 'mind-blowing', 'you won't believe', 'insane', 'bombshell', 'unbelievable', 'shocking', 'welcome to the', or 'final boss'.",
    ]

    if is_meme:
        mode_requirements = [
            "MEME RULES: build a sharp, relatable text-based tech meme. Use unnamed or generic industry roles only (e.g. 'the senior engineer', 'product teams', 'AI startups'). NEVER write a real person's name, quote, or likeness anywhere in the copy, and never mock anyone's character, relationships, or health.",
            "Slide 1 = the setup: a 6-10 word ALL-CAPS setup headline with no trailing period, plus 'highlight' (2-4 exact consecutive words from that headline) and a punchy one-sentence setup 'body'.",
            "Slide 2 = the two options or contrast: crisp headline (3-6 words, no trailing period), 'highlight' (1-3 exact words from the headline), and a 20-35 word body presenting the dilemma or contrast.",
            "Slide 3 = the punchline: crisp headline (3-6 words, no trailing period), 'highlight' (1-3 exact words from the headline), and a 20-35 word body landing the twist grounded in the real industry fact.",
            "Slide 4 = the sign-off: crisp headline, 'highlight', and a 20-35 word relatable sign-off ending with a light question readers will want to answer.",
            "Include 'image_search_query' under instagram: 2-4 concrete visual nouns for a non-person physical object matching the meme vibe (e.g. 'red button closeup', 'server rack dark', 'laptop screen dark'). Never describe a person, company name, or acronym.",
        ]
        voice = (
            "dry, witty tech-insider humour with crisp editorial restraint; relatable observations on tools, "
            "incentives, and workflows; no personal attacks, no real people named, and no cringe hype filler"
        )
    else:
        mode_requirements = [
            "CATEGORY FIT: keep the angle tightly aligned with the topic's content_pillar. AI RELEASES is only for a named launch or feature. Security, safety, and research stories belong in AI NEWS.",
            "No meme framing, mocking tone, or rumours presented as fact.",
            "CONCRETE SPECIFICITY: name the company, product, person's role, date, and figure on Slides 1-2 and in the LinkedIn body.",
            "Slide 1 = the hook: a 6-10 word ALL-CAPS headline stating the news, with no trailing period, plus 'highlight' (2-4 exact consecutive words from that headline) and a one-sentence 'body'.",
            "Slide 2 = what happened: crisp headline (3-6 words, no trailing period), 'highlight' (1-3 exact words from the headline), and a 20-35 word body with names, dates, and figures.",
            "Slide 3 = why it matters: the mechanism, context, or the detail most people miss. Same format as slide 2.",
            "Slide 4 = takeaway: crisp headline, 'highlight', and a 20-35 word body ending with a question that invites a reasoned discussion.",
            "Include 'image_search_query' under instagram: 2-4 concrete visual nouns for the physical subject of the story itself (security stories: 'server racks dark', 'network cables dark'; chips: 'gpu circuit board macro'; boardroom: 'conference table dark'; launches: 'laptop screen dark'). Never use company names, acronyms, unrelated scenes such as games or arcades unless the story is about them, or event titles.",
        ]
        voice = (
            "calm, precise news-desk voice with crisp, insightful commentary; no sensationalism, "
            "no clickbait, no insults, and no sexual or personal innuendo about anyone"
        )

    formatting_requirements = [
        "LinkedIn hook: 6-11 sharp words with NO trailing period.",
        "LinkedIn body: 3 tight paragraphs separated by \\n\\n (300 to 620 characters) with specific facts and figures. No speculation presented as fact.",
        "LinkedIn highlight: 2-4 exact consecutive words from linkedin.hook.",
        "LinkedIn cta: one question a reader would answer thoughtfully. Do NOT put hashtags in the cta text; hashtags go only in the hashtags list (3-5 items).",
        "Instagram caption: a one-line hook, one sentence with the key fact, then 'Source: <outlet or company name>' naming every source used. Do NOT put hashtags in the caption text; hashtags go only in the hashtags list. The caption must name its source(s).",
        "Include 'cover_image_prompt' under instagram: a cinematic, photorealistic editorial image prompt for the story with no text, no logos, no watermarks, and no identifiable real people.",
        "Return valid JSON only with keys linkedin and instagram. linkedin keys: hook, highlight, body, cta, hashtags. instagram keys: caption, hashtags, image_search_query, cover_image_prompt, slides.",
    ]

    payload: dict[str, Any] = {
        "task": (
            "Turn this topic into a text-based tech meme: a LinkedIn post and a 4-slide Instagram meme carousel built on the MEME RULES. Keep every factual reference accurate to the source."
            if is_meme
            else "Turn this verified AI and tech news story into a sharp, factual LinkedIn post and a 4-slide Instagram news carousel."
        ),
        "source_topic": topic,
        "audience": "readers who follow AI and tech business news and want a clear, accurate account of what happened and why it matters",
        "content_preferences": preferences,
        "voice": voice,
        "requirements": shared_requirements + mode_requirements + formatting_requirements,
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
                "image_search_query": "string",
                "cover_image_prompt": "string",
                "slides": [{"headline": "string", "highlight": "string", "body": "string"}],
            },
        },
    }
    if retry_reason:
        payload["retry_note"] = f"Previous output failed validation: {retry_reason}. Fix this and return valid JSON."
    return json.dumps(payload, ensure_ascii=False)
