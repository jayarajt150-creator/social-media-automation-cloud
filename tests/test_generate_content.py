"""Offline tests for funny fact content generation and real-photo poster rendering."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import generate_content as generator


def _pixel_data(img: Image.Image):
    getter = getattr(img, "get_flattened_data", None)
    return getter() if callable(getter) else img.getdata()


def _fake_jpeg_bytes(size=(900, 700), color=(40, 120, 190)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def valid_topic():
    return {
        "content_pillar": "AI NEWS",
        "title": "Nvidia shareholders ask board to revisit its CEO decision",
        "why_now": "Major investors have written to the board about the company's leadership.",
        "key_takeaways": [
            "Two named investors sent a letter to the board asking it to reconsider.",
            "The letter was reported by a named financial outlet.",
        ],
        "suggested_angle": "Explain the decision, the letter, and what the board has confirmed.",
        "hook": "Nvidia's investors want the board to revisit its CEO decision",
        "image_search_query": "data center servers dark",
        "source_urls": ["https://example.com/news/nvidia-shareholder-letter"],
    }


class ContentGeneratorTests(unittest.TestCase):
    def valid_content(self):
        return {
            "linkedin": {
                "hook": "Australia really lost a war to giant flightless birds",
                "highlight": "giant flightless birds",
                "body": "In 1932, 20,000 emus invaded Australian farms.\n\nThe army showed up with machine guns. The emus just ran faster and split into squads.",
                "cta": "Would you bet on the birds or the army?",
                "hashtags": ["FunFacts", "#WeirdHistory"],
            },
            "instagram": {
                "caption": "Nvidia's investors are asking the board to reconsider. Source: Reuters",
                "hashtags": ["FunFacts"],
                "image_search_query": "emu bird australia",
                "slides": [
                    {"headline": f"Slide {i}", "body": f"Funny punchy twist for slide {i}."}
                    for i in range(1, 5)
                ],
            },
        }

    def test_requires_exactly_four_slides(self):
        content = self.valid_content()
        content["instagram"]["slides"].pop()
        with self.assertRaisesRegex(ValueError, "exactly four"):
            generator.validate_content(content)

    def test_normalizes_hashtags(self):
        normalized = generator.validate_content(self.valid_content())
        self.assertEqual(normalized["linkedin"]["hashtags"], ["#FunFacts", "#WeirdHistory"])
        self.assertEqual(normalized["linkedin"]["highlight"], "giant flightless birds")
        self.assertEqual(normalized["instagram"]["image_search_query"], "emu bird australia")

    def test_generation_prompt_is_meme_only_with_safety_rules(self):
        prompt = json.loads(generator.build_prompt({"content_pillar": "AI MEMES", "title": "Test meme"}))
        self.assertEqual(prompt["content_preferences"], [generator.MEME_PREFERENCE])
        self.assertIn("text-based tech meme", prompt["task"])
        self.assertIn("news", json.loads(generator.build_prompt({"content_pillar": "AI NEWS"}))["task"])
        self.assertIn("MEME RULES", " ".join(prompt["requirements"]))
        self.assertIn("image_search_query", prompt["output_schema"]["instagram"])

    def test_topic_prompt_is_meme_only(self):
        prompt = generator.build_topic_prompt(["Old Fact"], recent_pillars=["AI MEMES"])
        self.assertIn("Every post is a text-based AI and tech meme", prompt)
        self.assertIn("Set content_pillar to exactly 'AI MEMES'", prompt)
        self.assertIn("- Old Fact", prompt)
        self.assertIn("Never a real person's appearance", prompt)
        self.assertNotIn("[TOP PRIORITY] AI NEWS:", prompt)

    def test_every_post_is_a_meme_pillar(self):
        for day in range(1, 10):
            picks = generator.pick_preferred_pillars(["AI MEMES", "AI NEWS"], day_seed=f"2026-12-{day:02d}")
            self.assertEqual(picks, [generator.MEME_PREFERENCE])

    def test_all_category_badges_format_without_clipping(self):
        expected_badges = {
            "AI NEWS",
            "AI RELEASES",
            "CHIPS & COMPUTE",
            "BOARDROOM WATCH",
            "AI HOW-TO",
            "AI BY THE NUMBERS",
            "AI MEMES",
        }
        actual = {generator.format_category_badge(pref) for pref in generator.CONTENT_PREFERENCES}
        self.assertEqual(actual, expected_badges)
        for badge in expected_badges:
            self.assertEqual(generator.format_category_badge(badge), badge)

    def test_niche_theme_is_fixed_and_renders_with_real_photo(self):
        chosen = {
            generator.get_theme("Same Topic", day_seed=f"2026-12-{day:02d}")["name"]
            for day in range(1, 20)
        }
        self.assertEqual(chosen, {"emerald_editorial"})

        fake_photo = Image.new("RGB", (1200, 900), (45, 115, 175))
        with tempfile.TemporaryDirectory() as directory:
            for theme in generator.EDITORIAL_THEMES:
                cover_path = Path(directory) / f"cover_{theme['name']}.png"
                slide2_path = Path(directory) / f"slide2_{theme['name']}.png"
                poster_path = Path(directory) / f"poster_{theme['name']}.png"
                slide = {
                    "headline": "Nvidia investors want the board to act.",
                    "highlight": "the board",
                    "body": "Two named investors sent a letter to the board.",
                }
                generator.render_slide(
                    slide, 1, "Nvidia CEO decision", cover_path, pillar="AI NEWS",
                    cover_image=fake_photo, theme=theme,
                )
                generator.render_slide(
                    slide, 2, "Nvidia CEO decision", slide2_path, pillar="AI NEWS",
                    cover_image=fake_photo, theme=theme,
                )
                generator.render_linkedin_poster(
                    headline=slide["headline"],
                    body="First sourced paragraph.\n\nSecond sourced paragraph.",
                    topic_title="Nvidia CEO decision",
                    output=poster_path,
                    pillar="AI NEWS",
                    cover_image=fake_photo,
                    highlight="the board",
                    theme=theme,
                )
                for p in (cover_path, slide2_path, poster_path):
                    with Image.open(p) as image:
                        self.assertEqual(image.size, (1080, 1350))
                        self.assertEqual(image.format, "PNG")

    def test_fetch_openverse_image_returns_photo(self):
        class FakeResp:
            def __init__(self, body: bytes, ctype: str):
                self._body = body
                self.headers = {"Content-Type": ctype}
            def read(self, *_args):
                return self._body
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        api_json = json.dumps({
            "results": [
                {"title": "Submarine ocean surface", "url": "https://live.staticflickr.com/test/photo.jpg", "width": 1024, "height": 768}
            ]
        }).encode("utf-8")
        jpeg = _fake_jpeg_bytes((1024, 768))

        with patch("generate_content.urllib.request.urlopen", side_effect=[
            FakeResp(api_json, "application/json"),
            FakeResp(jpeg, "image/jpeg"),
        ]):
            img = generator.fetch_openverse_image("submarine ocean")
        self.assertIsNotNone(img)
        self.assertEqual(img.size, (1024, 768))

    def test_fetch_wikipedia_image_returns_lead_photo(self):
        class FakeResp:
            def __init__(self, body: bytes, ctype: str):
                self._body = body
                self.headers = {"Content-Type": ctype}
            def read(self, *_args):
                return self._body
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        api_json = json.dumps({
            "query": {
                "pages": {
                    "1": {
                        "index": 1,
                        "title": "Emu",
                        "thumbnail": {
                            "source": "https://upload.wikimedia.org/test/1280px-emu.jpg",
                            "width": 1280,
                            "height": 850,
                        },
                    }
                }
            }
        }).encode("utf-8")
        jpeg = _fake_jpeg_bytes((1280, 850))

        with patch("generate_content.urllib.request.urlopen", side_effect=[
            FakeResp(api_json, "application/json"),
            FakeResp(jpeg, "image/jpeg"),
        ]):
            img = generator.fetch_wikipedia_image("Great Emu War")
        self.assertIsNotNone(img)
        self.assertEqual(img.size, (1280, 850))

    def test_fetch_wikimedia_image_returns_photo(self):
        class FakeResp:
            def __init__(self, body: bytes, ctype: str):
                self._body = body
                self.headers = {"Content-Type": ctype}
            def read(self, *_args):
                return self._body
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        api_json = json.dumps({
            "query": {
                "pages": {
                    "1": {
                        "imageinfo": [{
                            "mime": "image/jpeg",
                            "width": 2000,
                            "height": 1400,
                            "thumburl": "https://upload.wikimedia.org/test/1280px-emu.jpg",
                        }]
                    }
                }
            }
        }).encode("utf-8")
        jpeg = _fake_jpeg_bytes((1280, 900))

        with patch("generate_content.urllib.request.urlopen", side_effect=[
            FakeResp(api_json, "application/json"),
            FakeResp(jpeg, "image/jpeg"),
        ]):
            img = generator.fetch_wikimedia_image("emu bird")
        self.assertIsNotNone(img)
        self.assertEqual(img.size, (1280, 900))

    def test_fetch_unsplash_image_returns_photo(self):
        class FakeResp:
            def __init__(self, body: bytes, ctype: str):
                self._body = body
                self.headers = {"Content-Type": ctype}
            def read(self, *_args):
                return self._body
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        api_json = json.dumps({
            "results": [{"urls": {"regular": "https://images.unsplash.com/photo-123"}}]
        }).encode("utf-8")
        jpeg = _fake_jpeg_bytes((1080, 1350))

        with patch.dict(os.environ, {"UNSPLASH_ACCESS_KEY": "test-unsplash-key"}), \
             patch("generate_content.urllib.request.urlopen", side_effect=[
                 FakeResp(api_json, "application/json"),
                 FakeResp(jpeg, "image/jpeg"),
             ]):
            img = generator.fetch_unsplash_image("podcast microphone")
        self.assertIsNotNone(img)
        self.assertEqual(img.size, (1080, 1350))

    def test_fetch_pixabay_image_returns_photo(self):
        class FakeResp:
            def __init__(self, body: bytes, ctype: str):
                self._body = body
                self.headers = {"Content-Type": ctype}
            def read(self, *_args):
                return self._body
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        api_json = json.dumps({
            "hits": [{"largeImageURL": "https://cdn.pixabay.com/photo/123.jpg", "imageWidth": 1200, "imageHeight": 900}]
        }).encode("utf-8")
        jpeg = _fake_jpeg_bytes((1200, 900))

        with patch.dict(os.environ, {"PIXABAY_API_KEY": "test-pixabay-key"}), \
             patch("generate_content.urllib.request.urlopen", side_effect=[
                 FakeResp(api_json, "application/json"),
                 FakeResp(jpeg, "image/jpeg"),
             ]):
            img = generator.fetch_pixabay_image("podcast microphone")
        self.assertIsNotNone(img)
        self.assertEqual(img.size, (1200, 900))

    def test_fetch_cover_image_prefers_stock_and_never_sends_raw_title_to_wikipedia(self):
        fake_img = Image.new("RGB", (900, 700), (20, 40, 80))
        topic = {
            "content_pillar": "AI TOOLBOX",
            "title": "Turn Any Boring Document Into a Podcast",
            "image_search_query": "podcast microphone headphones neon",
        }
        with patch.object(generator, "fetch_unsplash_image", return_value=None), \
             patch.object(generator, "fetch_pixabay_image", return_value=None), \
             patch.object(generator, "fetch_pexels_image", return_value=None), \
             patch.object(generator, "fetch_openverse_image", return_value=fake_img) as mock_ov, \
             patch.object(generator, "fetch_wikimedia_image", return_value=None), \
             patch.object(generator, "fetch_wikipedia_image", return_value=None) as mock_wiki:
            chosen = generator.fetch_cover_image(topic, search_query=topic["image_search_query"])
        self.assertIs(chosen, fake_img)
        mock_ov.assert_called_once_with("podcast microphone headphones neon")
        mock_wiki.assert_not_called()

        with patch.object(generator, "fetch_unsplash_image", return_value=None), \
             patch.object(generator, "fetch_pixabay_image", return_value=None), \
             patch.object(generator, "fetch_pexels_image", return_value=None), \
             patch.object(generator, "fetch_openverse_image", return_value=None), \
             patch.object(generator, "fetch_wikimedia_image", return_value=None), \
             patch.object(generator, "fetch_wikipedia_image", return_value=None) as mock_wiki_fallback:
            generator.fetch_cover_image(topic, search_query=topic["image_search_query"])
        for call in mock_wiki_fallback.call_args_list:
            self.assertNotIn("Boring", call.args[0])
            self.assertNotIn("Document", call.args[0])

    def test_format_footer_tag_matches_category(self):
        self.assertEqual(generator.format_footer_tag("AI NEWS", generator.NEWS_THEME), "BREAKING IN AI")
        self.assertEqual(generator.format_footer_tag("AI HOW-TO", generator.NEWS_THEME), "TRY THIS")
        self.assertEqual(generator.format_footer_tag("CHIPS & COMPUTE", generator.NEWS_THEME), "THE HARDWARE STORY")

    def test_resolve_brand_visual_context_maps_major_ai_brands(self):
        anthropic_ctx = generator.resolve_brand_visual_context(
            {"title": "Anthropic Blocks Claude From Cybersecurity Research"}
        )
        self.assertEqual(anthropic_ctx["person"], "Dario Amodei")
        self.assertEqual(anthropic_ctx["wikimedia_logo"], "File:Claude AI symbol.svg")

        openai_ctx = generator.resolve_brand_visual_context({"title": "OpenAI launches ChatGPT desktop workflow"})
        self.assertEqual(openai_ctx["person"], "Sam Altman")
        self.assertEqual(openai_ctx["wikimedia_logo"], "File:ChatGPT-Logo.svg")

        gemini_ctx = generator.resolve_brand_visual_context({"title": "Google Gemini drops major reasoning upgrade"})
        self.assertEqual(gemini_ctx["person"], "Sundar Pichai")

        nvidia_ctx = generator.resolve_brand_visual_context({"title": "NVIDIA board faces investor lawsuit"})
        self.assertEqual(nvidia_ctx["person"], "Jensen Huang")

    def test_fetch_person_portrait_and_brand_logo_render_on_cover_and_poster(self):
        portrait = Image.new("RGB", (1000, 1200), (35, 50, 75))
        logo = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        for x in range(40, 160):
            for y in range(40, 160):
                logo.putpixel((x, y), (217, 119, 87, 255))

        slide = {
            "headline": "ANTHROPIC JUST DROPPED CLAUDE SKILLS FOR EVERY WORKFLOW",
            "highlight": "CLAUDE SKILLS",
            "body": "Turn repeated instructions into reusable skills.",
        }
        with tempfile.TemporaryDirectory() as directory:
            cover_path = Path(directory) / "slide1.png"
            poster_path = Path(directory) / "poster.png"
            generator.render_slide(
                slide,
                1,
                "Anthropic Claude Skills",
                cover_path,
                pillar="AI FRONTIER",
                cover_image=portrait,
                theme=generator.NEWS_THEME,
                brand_logo=logo,
                brand_badge_bg=(250, 246, 240),
                portrait_stage=True,
            )
            generator.render_linkedin_poster(
                headline="Anthropic just launched Claude Skills",
                body="Reusable instruction packs make Claude far smarter at domain work.",
                topic_title="Anthropic Claude Skills",
                output=poster_path,
                pillar="AI FRONTIER",
                cover_image=portrait,
                highlight="Claude Skills",
                theme=generator.NEWS_THEME,
                brand_logo=logo,
                brand_badge_bg=(250, 246, 240),
                portrait_stage=True,
            )
            with Image.open(cover_path) as cov:
                self.assertEqual(cov.size, (1080, 1350))
                # Medallion ring on upper-right should contain crisp white ring pixels
                ring_crop = cov.crop((1080 - 340, 100, 1080 - 70, 370))
                self.assertTrue(any(p[0] > 240 and p[1] > 240 and p[2] > 240 for p in _pixel_data(ring_crop)))
            with Image.open(poster_path) as post:
                self.assertEqual(post.size, (1080, 1350))
                ring_crop_post = post.crop((1080 - 290, 80, 1080 - 60, 310))
                self.assertTrue(any(p[0] > 240 and p[1] > 240 and p[2] > 240 for p in _pixel_data(ring_crop_post)))

    def test_live_signals_prioritizes_claude_openai_gemini_first(self):
        mixed = [
            {"source": "Google Trends", "title": "Random viral snack recipe", "url": "https://example.com/1"},
            {"source": "Hacker News", "title": "New Claude Skills workflow for teams", "url": "https://example.com/2"},
            {"source": "The Verge", "title": "Smartphone camera upgrade", "url": "https://example.com/3"},
            {"source": "OpenAI News", "title": "OpenAI updates ChatGPT memory and Gemini comparison", "url": "https://example.com/4"},
        ]
        sorted_signals = generator.prioritize_ai_signals(mixed)
        self.assertIn("Claude Skills", sorted_signals[0]["title"])
        self.assertIn("OpenAI", sorted_signals[1]["title"])

    def test_parse_rss_feed_items_parses_rss_and_filters_tragedies(self):
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss><channel>
          <item>
            <title>OpenAI launches fast local coding tool</title>
            <link>https://example.com/ai-tool</link>
          </item>
          <item>
            <title>AI model accused of harassment in new report</title>
            <link>https://example.com/harassment-report</link>
          </item>
        </channel></rss>"""
        items = generator.parse_rss_feed_items(xml, "TechFeed", limit=5)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["source"], "TechFeed")
        self.assertEqual(items[0]["title"], "OpenAI launches fast local coding tool")
        self.assertEqual(items[0]["url"], "https://example.com/ai-tool")

    def test_topic_prompt_includes_live_signals_when_supplied(self):
        prompt = generator.build_topic_prompt(
            [],
            live_signals=[{
                "source": "Product Hunt",
                "title": "Raycast Focus 2.0",
                "url": "https://example.com/raycast",
            }],
        )
        self.assertIn("Product Hunt", prompt)
        self.assertIn("Raycast Focus 2.0", prompt)
        self.assertIn("https://example.com/raycast", prompt)

    def test_validate_topic_rejects_personal_or_sexual_stories_about_real_people(self):
        for title in (
            "Report says an Nvidia executive had an affair with a colleague",
            "Tech CEO intimate relationship with an employee revealed",
        ):
            t = valid_topic()
            t["title"] = title
            with self.assertRaisesRegex(ValueError, "private life or sexual content"):
                generator._validate_topic(t, set())

    def test_validate_topic_requires_a_source_url(self):
        t = valid_topic()
        t["source_urls"] = []
        with self.assertRaisesRegex(ValueError, "at least one https"):
            generator._validate_topic(t, set())

    def test_instagram_caption_must_name_its_source(self):
        c = self.valid_content()
        c["instagram"]["caption"] = "Nvidia's investors are asking the board to reconsider."
        with self.assertRaisesRegex(ValueError, "name its source"):
            generator.validate_content(c)

    def test_hashtags_are_removed_from_cta_and_caption_text(self):
        c = self.valid_content()
        c["linkedin"]["cta"] = "Which defence would you trust most? #CyberSecurity #AI"
        c["instagram"]["caption"] = "Investors want a review. Source: Reuters #AI #Tech"
        normalized = generator.validate_content(c)
        self.assertEqual(normalized["linkedin"]["cta"], "Which defence would you trust most?")
        self.assertNotIn("#", normalized["instagram"]["caption"])
        self.assertIn("Source: Reuters", normalized["instagram"]["caption"])

    def test_blunt_overclaims_are_rejected(self):
        c = self.valid_content()
        c["linkedin"]["body"] = "The method completely stopped every automated attack."
        with self.assertRaisesRegex(ValueError, "overclaims"):
            generator.validate_content(c)

    def test_unmatched_publisher_domain_never_fetches_a_favicon(self):
        topic = {"brand_name": "The Verge", "brand_domain": "theverge.com", "title": "Researchers test a new defence"}
        ctx = generator.resolve_brand_visual_context(topic, "Researchers test a new defence")
        self.assertEqual(ctx["domain"], "")
        self.assertEqual(ctx["wikimedia_logo"], "")
        with patch.object(generator, "_download_logo_rgba", return_value=None) as mock_dl:
            self.assertIsNone(generator.fetch_brand_logo(ctx))
        mock_dl.assert_not_called()

    def test_registry_brand_uses_registry_domain_not_model_domain(self):
        topic = {"brand_name": "NVIDIA", "brand_domain": "example.org", "title": "NVIDIA news"}
        ctx = generator.resolve_brand_visual_context(topic, "NVIDIA news")
        self.assertEqual(ctx["domain"], "nvidia.com")

    def test_brand_default_person_never_drives_the_cover(self):
        topic = {
            "title": "NVIDIA expands AI data center footprint",
            "hook": "NVIDIA adds new data center capacity",
            "featured_person": "Jensen Huang",
        }
        self.assertEqual(generator.story_featured_person(topic, topic["hook"]), "")
        topic["title"] = "Jensen Huang says the company will expand data centers"
        self.assertEqual(generator.story_featured_person(topic, topic["hook"]), "Jensen Huang")

        registry_only = {"title": "NVIDIA expands AI data center footprint", "brand_name": "NVIDIA"}
        with patch.object(generator, "fetch_person_portrait") as mock_portrait, \
             patch.object(generator, "fetch_unsplash_image", return_value=None), \
             patch.object(generator, "fetch_pixabay_image", return_value=None), \
             patch.object(generator, "fetch_pexels_image", return_value=None), \
             patch.object(generator, "fetch_openverse_image", return_value=Image.new("RGB", (900, 700))), \
             patch.object(generator, "fetch_wikimedia_image", return_value=None):
            generator.fetch_cover_image(registry_only, search_query="data center servers dark", person_name="")
        mock_portrait.assert_not_called()

    def test_meme_copy_cannot_name_a_real_public_figure(self):
        topic = {"content_pillar": "AI MEMES", "title": "Two buttons for AI speed", "featured_person": ""}
        content = self.valid_content()
        content["instagram"]["slides"][1]["body"] = "Sam Altman presses the fast button again."
        with self.assertRaisesRegex(ValueError, "real public figure"):
            generator.check_meme_copy(topic, content)

    def test_generic_meme_copy_passes_and_other_pillars_are_not_checked(self):
        meme_topic = {"content_pillar": "AI MEMES", "title": "Two buttons for AI speed", "featured_person": ""}
        generator.check_meme_copy(meme_topic, self.valid_content())
        news_topic = {"content_pillar": "AI NEWS", "title": "Sam Altman news", "featured_person": "Sam Altman"}
        content = self.valid_content()
        content["instagram"]["slides"][1]["body"] = "Sam Altman spoke about the release."
        generator.check_meme_copy(news_topic, content)

    def test_memes_never_use_a_person_photo_for_the_cover(self):
        meme = {"content_pillar": "AI MEMES", "title": "Sam Altman says AI is moving fast", "featured_person": "Sam Altman"}
        self.assertEqual(generator.cover_person_for(meme, "Sam Altman says AI is moving fast"), "")
        news = {"content_pillar": "AI NEWS", "title": "Sam Altman says AI is moving fast", "featured_person": "Sam Altman"}
        self.assertEqual(generator.cover_person_for(news, "Sam Altman says AI is moving fast"), "Sam Altman")

    def test_topic_pillar_is_forced_to_meme(self):
        topic = valid_topic()
        topic["content_pillar"] = "AI NEWS"
        validated = generator._validate_topic(topic, set())
        self.assertEqual(validated["content_pillar"], "AI MEMES")

    def test_meme_copy_task_is_used_for_meme_topics(self):
        meme_prompt = json.loads(generator.build_prompt({"content_pillar": "AI MEMES", "title": "Two buttons"}))
        news_prompt = json.loads(generator.build_prompt({"content_pillar": "AI NEWS", "title": "Chip news"}))
        self.assertIn("text-based tech meme", meme_prompt["task"])
        self.assertIn("news", news_prompt["task"])

    def test_niche_signal_filter_keeps_ai_news_and_drops_off_topic_headlines(self):
        self.assertTrue(generator._is_niche_signal({"title": "Nvidia unveils new GPU for data centers"}))
        self.assertTrue(generator._is_niche_signal({"title": "OpenAI updates ChatGPT memory"}))
        self.assertFalse(generator._is_niche_signal({"title": "Best snack recipes for a picnic"}))
        self.assertFalse(generator._is_niche_signal({"title": "Chipmaking cookbook for beginners"}))

    def test_validate_content_rejects_banned_slop_phrases(self):
        for slop in ("Welcome to TikTok's latest fever dream.", "Stop doing this like an absolute caveman."):
            c = self.valid_content()
            c["linkedin"]["body"] = slop
            with self.assertRaisesRegex(ValueError, "banned AI-slop phrase"):
                generator.validate_content(c)

    def test_clean_display_headline_strips_trailing_period_only(self):
        self.assertEqual(generator._clean_display_headline("Bold headline."), "Bold headline")
        self.assertEqual(generator._clean_display_headline("Wait, really?"), "Wait, really?")
        self.assertEqual(generator._clean_display_headline("No way!"), "No way!")

    def test_format_category_badge_never_truncates_mid_word(self):
        self.assertEqual(
            generator.format_category_badge(generator.CONTENT_PREFERENCES[2]),
            "CHIPS & COMPUTE",
        )
        custom = generator.format_category_badge(
            "Ultra Long Custom Fun Category Name For Everyone", max_chars=24
        )
        self.assertLessEqual(len(custom), 24)
        self.assertEqual(custom, "ULTRA LONG CUSTOM FUN")

    def test_find_highlight_span_matches_requested_words_and_falls_back(self):
        words = ["PEPSI", "ONCE", "OWNED", "17", "SUBMARINES"]
        self.assertEqual(generator.find_highlight_span(words, "17 submarines"), (3, 4))
        self.assertIsNotNone(generator.find_highlight_span(words, "not present"))

    def test_gemini_parser_ignores_thought_parts(self):
        expected = self.valid_content()
        response = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {
                    "parts": [
                        {"text": "Internal reasoning.", "thought": True},
                        {"text": json.dumps(expected)},
                    ]
                },
            }]
        }
        self.assertEqual(generator.parse_gemini_response(response), expected)

    def test_gemini_parser_populates_verified_grounding_urls_when_empty(self):
        topic = valid_topic()
        topic["source_urls"] = []
        response = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"text": json.dumps(topic)}]},
                "groundingMetadata": {
                    "groundingChunks": [
                        {"web": {"uri": "https://en.wikipedia.org/wiki/Emu_War"}},
                        {"web": {"uri": "http://insecure.example/skip"}},
                    ]
                },
            }]
        }
        parsed = generator.parse_gemini_response(response)
        self.assertEqual(parsed["source_urls"], ["https://en.wikipedia.org/wiki/Emu_War"])

    def test_gemini_parser_accepts_markdown_fenced_json(self):
        expected = self.valid_content()
        fence = chr(96) * 3
        response = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {
                    "parts": [
                        {"text": "Here is the result:\n" + fence + "json\n" + json.dumps(expected) + "\n" + fence}
                    ]
                },
            }]
        }
        self.assertEqual(generator.parse_gemini_response(response), expected)

    def test_gemini_parser_reports_truncated_output(self):
        response = {
            "candidates": [{
                "finishReason": "MAX_TOKENS",
                "content": {"parts": [{"text": '{"linkedin":'}]},
            }]
        }
        with self.assertRaisesRegex(ValueError, "MAX_TOKENS.*cut off"):
            generator.parse_gemini_response(response)

    def test_no_publishing_methods_exist(self):
        self.assertFalse(hasattr(generator, "publish_to_linkedin"))
        self.assertFalse(hasattr(generator, "publish_to_instagram"))

    def test_dry_run_main_exits_zero_and_uses_posix_paths(self):
        with tempfile.TemporaryDirectory(dir=generator.ROOT, prefix=".test_dry_run_") as directory:
            temp = Path(directory)
            content_file = temp / "latest_content.json"
            history_file = temp / "content_history.json"
            carousel_dir = temp / "carousel"
            with patch.object(sys, "argv", ["generate_content.py", "--dry-run"]), \
                 patch.object(generator, "CONTENT_FILE", content_file), \
                 patch.object(generator, "CONTENT_HISTORY_FILE", history_file), \
                 patch.object(generator, "CAROUSEL_DIR", carousel_dir):
                result = generator.main()
            self.assertEqual(result, 0)
            package = json.loads(content_file.read_text(encoding="utf-8"))
            self.assertIn("theme", package)
            self.assertIn("layout", package)
            self.assertNotIn("\\", package["linkedin"]["poster_path"])
            for p in package["instagram"]["image_paths"]:
                self.assertNotIn("\\", p)

    def test_scheduled_run_requires_gemini_secrets(self):
        env = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GEMINI_MODEL")}
        with patch.object(sys, "argv", ["generate_content.py"]), \
             patch.dict(os.environ, env, clear=True), \
             patch.object(generator, "_post_gemini") as mock_post:
            with self.assertRaisesRegex(ValueError, "GEMINI_API_KEY"):
                generator.main()
            mock_post.assert_not_called()

    def test_select_topic_rejects_duplicate_title_and_retries(self):
        history = [
            {"topic_title": "Same Title", "status": "generated_not_published", "generated_at": "2026-01-01T00:00:00+00:00"}
        ]
        dup = valid_topic()
        dup["title"] = "same title!"
        fresh = valid_topic()
        fresh["title"] = "A Brand New Verified Story"
        with patch.object(generator, "_post_gemini", side_effect=[dup, fresh]) as mocked:
            chosen = generator.select_topic(history, "k", "m", max_attempts=2)
        self.assertEqual(chosen["title"], "A Brand New Verified Story")
        self.assertEqual(mocked.call_count, 2)

    def test_select_topic_deduplicates_against_publishing_ledger(self):
        ledger = {"items": {"abc": {"source_topic": "Already Published Fact"}}}
        dup = valid_topic()
        dup["title"] = "already published fact!"
        with patch.object(generator, "_post_gemini", return_value=dup):
            with self.assertRaises(ValueError):
                generator.select_topic([], "k", "m", ledger=ledger, max_attempts=1)

    def test_select_topic_rejects_non_https_source(self):
        topic = valid_topic()
        topic["source_urls"] = ["http://example.com/x"]
        with patch.object(generator, "_post_gemini", return_value=topic):
            with self.assertRaises(ValueError):
                generator.select_topic([], "k", "m", max_attempts=1)

    def test_search_grounding_quota_429_falls_back_to_standard_json(self):
        expected = valid_topic()
        with patch.object(
            generator,
            "_post_gemini_once",
            side_effect=[RuntimeError("Gemini API returned HTTP 429: quota exceeded"), expected],
        ) as mocked:
            result = generator._post_gemini("k", "m", "prompt", use_search_grounding=True)
        self.assertEqual(result, expected)
        self.assertEqual(mocked.call_count, 2)

    def test_slide_one_cover_photo_fills_entire_slide_without_black_margins(self):
        photo = Image.new("RGB", (900, 1200), (90, 150, 220))
        slide = {
            "headline": "OpenAI updates real-time controls",
            "highlight": "real-time controls",
            "body": "Faster moderation checks.",
        }
        cinematic_theme = next(
            (t for t in generator.EDITORIAL_THEMES if t.get("layout") == "cinematic_frame"),
            generator.NEWS_THEME,
        )
        with tempfile.TemporaryDirectory() as directory:
            for idx, (portrait_stage, theme) in enumerate(
                ((True, generator.NEWS_THEME), (False, cinematic_theme))
            ):
                cover_path = Path(directory) / f"slide1_{idx}.png"
                generator.render_slide(
                    slide,
                    1,
                    "OpenAI Controls",
                    cover_path,
                    pillar="AI FRONTIER",
                    cover_image=photo,
                    theme=theme,
                    portrait_stage=portrait_stage,
                )
                with Image.open(cover_path) as cov:
                    self.assertEqual(cov.size, (1080, 1350))
                    # Edges and upper half must carry the full-bleed reference photo with zero black bars or top vignette.
                    for point in ((20, 260), (1060, 460), (540, 60), (20, 560)):
                        self.assertGreater(cov.getpixel(point)[2], 170, f"Pixel at {point} was unexpectedly dark")
                    # Lower headline zone stays gently darkened yet still translucent (not solid black).
                    lower_b = cov.getpixel((540, 1260))[2]
                    self.assertLess(lower_b, 140)
                    self.assertGreater(lower_b, 45)

    def test_validate_topic_rejects_duplicate_source_url_and_rephrased_title(self):
        used_titles = {
            generator._normalize_topic_title("OpenAI Just Deployed Real-Time Safety Interventions")
        }
        used_urls = generator.collect_used_urls(
            [{"source_urls": ["https://openai.com/index/real-time-safety/"]}]
        )

        rephrased = valid_topic()
        rephrased["title"] = "OpenAI Deploys Real-Time Safety Interventions"
        rephrased["source_urls"] = ["https://example.com/fresh-link"]
        with self.assertRaisesRegex(ValueError, "closely duplicates"):
            generator._validate_topic(rephrased, used_titles, used_urls=used_urls)

        same_url = valid_topic()
        same_url["source_urls"] = ["https://openai.com/index/real-time-safety?utm_source=rss"]
        with self.assertRaisesRegex(ValueError, "URL"):
            generator._validate_topic(same_url, used_titles, used_urls=used_urls)

    def test_filter_fresh_live_signals_drops_used_urls_and_similar_titles(self):
        used_titles = {
            generator._normalize_topic_title("OpenAI Just Deployed Real-Time Safety Interventions")
        }
        used_urls = {generator._normalize_url("https://openai.com/index/safety-post")}
        signals = [
            {
                "source": "OpenAI News",
                "title": "Brand new safety post headline",
                "url": "https://openai.com/index/safety-post/?utm_source=feed",
            },
            {
                "source": "TechFeed",
                "title": "OpenAI Deploys Real-Time Safety Interventions",
                "url": "https://example.com/different-url",
            },
            {
                "source": "Anthropic",
                "title": "Claude Skills adds reusable workspace templates",
                "url": "https://anthropic.com/news/claude-skills",
            },
        ]
        fresh = generator.filter_fresh_live_signals(signals, used_titles, used_urls)
        self.assertEqual(len(fresh), 1)
        self.assertIn("Claude Skills", fresh[0]["title"])

    def test_parse_rss_feed_items_filters_violent_and_threat_policy_stories(self):
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss><channel>
          <item>
            <title>OpenAI teaches ChatGPT to intervene during violent threats</title>
            <link>https://openai.com/index/violent-threats</link>
          </item>
          <item>
            <title>Anthropic releases new Claude Skills workflow</title>
            <link>https://anthropic.com/news/claude-skills</link>
          </item>
        </channel></rss>"""
        items = generator.parse_rss_feed_items(xml, "TechFeed", limit=5)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Anthropic releases new Claude Skills workflow")

    def test_poster_body_fits_card(self):
        def _body_pixels_below_card(img):
            body_fill = (241, 245, 249)  # NEWS_THEME["body"] #F1F5F9
            found = 0
            for y in range(1262, 1284):
                for x in range(90, 990):
                    if img.getpixel((x, y)) == body_fill:
                        found += 1
            return found

        with tempfile.TemporaryDirectory(dir=generator.ROOT) as directory:
            output = Path(directory) / "poster.png"
            long_body = " ".join(["This is a complete funny sentence for testing layout fit."] * 20)
            self.assertGreaterEqual(len(long_body), 900)
            generator.render_linkedin_poster(
                headline="A wild headline for the poster",
                body=long_body,
                topic_title="Test fact",
                output=output,
                pillar="WEIRD HISTORY",
                theme=generator.NEWS_THEME,
            )
            with Image.open(output) as image:
                self.assertEqual(_body_pixels_below_card(image), 0)

    def test_content_mode_env_switches_between_meme_news_and_auto(self):
        with patch.dict(os.environ, {"CONTENT_MODE": "news"}):
            self.assertEqual(generator.active_content_mode(), "news")
            picks = generator.pick_preferred_pillars(["AI NEWS"], day_seed="2026-12-14")
            self.assertTrue(all(generator.MEME_PILLAR not in p for p in picks))
            topic = valid_topic()
            topic["content_pillar"] = "AI MEMES"
            with self.assertRaisesRegex(ValueError, "disabled when CONTENT_MODE=news"):
                generator._validate_topic(topic, set())

        with patch.dict(os.environ, {"CONTENT_MODE": "auto"}):
            self.assertEqual(generator.active_content_mode(), "auto")
            picks = generator.pick_preferred_pillars(["AI NEWS"], day_seed="2026-12-14")
            self.assertEqual(len(picks), 3)
            self.assertIn(generator.MEME_PREFERENCE, picks)

        with patch.dict(os.environ, {"CONTENT_MODE": "invalid_mode"}):
            with self.assertRaisesRegex(ValueError, "Unsupported CONTENT_MODE"):
                generator.active_content_mode()

    def test_meme_prompt_has_no_contradictory_news_instructions(self):
        meme_prompt = json.loads(generator.build_prompt({"content_pillar": "AI MEMES", "title": "Two buttons"}))
        meme_reqs = " ".join(meme_prompt["requirements"])
        self.assertIn("MEME RULES", meme_reqs)
        self.assertNotIn("No meme framing", meme_reqs)
        self.assertNotIn("Slide 2 = what happened", meme_reqs)
        self.assertNotIn("Slide 3 = why it matters", meme_reqs)

        news_prompt = json.loads(generator.build_prompt({"content_pillar": "AI NEWS", "title": "Chip news"}, mode="news"))
        news_reqs = " ".join(news_prompt["requirements"])
        self.assertIn("No meme framing", news_reqs)
        self.assertIn("Slide 2 = what happened", news_reqs)
        self.assertNotIn("MEME RULES", news_reqs)

    def test_validate_topic_rejects_bare_homepage_and_generic_hub_urls(self):
        for bad_url in (
            "https://www.reuters.com",
            "https://anthropic.com/",
            "https://blogs.nvidia.com",
            "https://stripe.com/news",
            "https://github.com/features/copilot",
        ):
            self.assertFalse(generator.is_specific_article_url(bad_url), f"Expected rejection for {bad_url}")
            t = valid_topic()
            t["source_urls"] = [bad_url]
            with self.assertRaisesRegex(ValueError, "specific article URLs"):
                generator._validate_topic(t, set())

        used = generator.collect_used_urls([
            {"source_urls": ["https://www.reuters.com", "https://example.com/news/real-story"]}
        ])
        self.assertNotIn("www.reuters.com", used)
        self.assertIn("example.com/news/real-story", used)

    def test_gemini_parser_replaces_bare_homepage_with_grounding_urls(self):
        topic = valid_topic()
        topic["source_urls"] = ["https://www.reuters.com"]
        response = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"text": json.dumps(topic)}]},
                "groundingMetadata": {
                    "groundingChunks": [
                        {"web": {"uri": "https://www.reuters.com/technology/ai-chip-deal-2026-12-14/"}},
                    ]
                },
            }]
        }
        parsed = generator.parse_gemini_response(response)
        self.assertEqual(
            parsed["source_urls"],
            ["https://www.reuters.com/technology/ai-chip-deal-2026-12-14/"],
        )

    def test_fetch_openverse_image_enforces_commercial_modification_license(self):
        class FakeResp:
            def __init__(self, body: bytes, ctype: str):
                self._body = body
                self.headers = {"Content-Type": ctype}
            def read(self, *_args):
                return self._body
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        requested_urls = []
        api_json = json.dumps({
            "results": [
                {
                    "title": "Server rack dark",
                    "url": "https://live.staticflickr.com/test/nc_nd.jpg",
                    "license": "by-nc-nd",
                    "width": 1024,
                    "height": 768,
                },
                {
                    "title": "Server rack dark",
                    "url": "https://live.staticflickr.com/test/cc0.jpg",
                    "license": "cc0",
                    "width": 1024,
                    "height": 768,
                },
            ]
        }).encode("utf-8")
        jpeg = _fake_jpeg_bytes((1024, 768))

        def fake_urlopen(req, timeout=15):
            requested_urls.append(req.full_url)
            if len(requested_urls) == 1:
                return FakeResp(api_json, "application/json")
            return FakeResp(jpeg, "image/jpeg")

        with patch("generate_content.urllib.request.urlopen", side_effect=fake_urlopen):
            img = generator.fetch_openverse_image("server rack dark")
        self.assertIsNotNone(img)
        self.assertIn("license_type=commercial%2Cmodification", requested_urls[0])
        self.assertEqual(requested_urls[1], "https://live.staticflickr.com/test/cc0.jpg")

    def test_fetch_cover_image_prioritizes_gemini_image_model_ahead_of_openverse(self):
        generated_img = Image.new("RGB", (900, 1200), (15, 30, 60))
        topic = {
            "content_pillar": "AI NEWS",
            "title": "NVIDIA expands data center chips",
            "image_search_query": "gpu circuit board macro",
        }
        with patch.dict(os.environ, {"GEMINI_IMAGE_MODEL": "imagen-3.0-generate-002"}), \
             patch.object(generator, "fetch_unsplash_image", return_value=None), \
             patch.object(generator, "fetch_pixabay_image", return_value=None), \
             patch.object(generator, "fetch_pexels_image", return_value=None), \
             patch.object(generator, "generate_cover_image_gemini", return_value=generated_img) as mock_gem, \
             patch.object(generator, "fetch_openverse_image") as mock_ov:
            chosen = generator.fetch_cover_image(
                topic,
                image_prompt="Dramatic dark server hall",
                api_key="test-key",
                search_query="gpu circuit board macro",
            )
        self.assertIs(chosen, generated_img)
        mock_gem.assert_called_once()
        mock_ov.assert_not_called()

    def test_bundled_ttf_fonts_load_from_assets(self):
        for filename in ("BarlowCondensed-Bold.ttf", "IBMPlexSans-Regular.ttf", "IBMPlexSans-Bold.ttf"):
            self.assertTrue((generator.FONTS_DIR / filename).is_file(), f"Missing bundled font {filename}")
        for bold, condensed in ((True, True), (True, False), (False, False)):
            loaded = generator.font(32, bold=bold, condensed=condensed)
            self.assertTrue(hasattr(loaded, "path"))
            self.assertIn("assets", str(loaded.path).replace("\\", "/"))

    def test_slides_and_poster_omit_top_left_tag_and_bottom_brand_watermark(self):
        bright_photo = Image.new("RGB", (900, 1200), (90, 150, 220))
        slide = {
            "headline": "AI MEME SETUP HEADLINE",
            "highlight": "SETUP HEADLINE",
            "body": "Short relatable setup line.",
        }
        with tempfile.TemporaryDirectory() as directory:
            slide1_photo = Path(directory) / "slide1_photo.png"
            poster_photo = Path(directory) / "poster_photo.png"
            slide1_dark = Path(directory) / "slide1_dark.png"
            poster_dark = Path(directory) / "poster_dark.png"

            generator.render_slide(slide, 1, "Meme test", slide1_photo, pillar="AI MEMES", cover_image=bright_photo)
            generator.render_linkedin_poster(
                headline="AI MEME SETUP HEADLINE",
                body="Short body paragraph.",
                topic_title="Meme test",
                output=poster_photo,
                pillar="AI MEMES",
                cover_image=bright_photo,
            )
            generator.render_slide(slide, 1, "Meme test", slide1_dark, pillar="AI MEMES", cover_image=None)
            generator.render_linkedin_poster(
                headline="AI MEME SETUP HEADLINE",
                body="Short body paragraph.",
                topic_title="Meme test",
                output=poster_dark,
                pillar="AI MEMES",
                cover_image=None,
            )

            # Top-left area (where the category pill used to sit) must remain untouched bright photo.
            for path in (slide1_photo, poster_photo):
                with Image.open(path) as img:
                    for pt in ((90, 88), (150, 88), (210, 88)):
                        self.assertGreater(img.getpixel(pt)[2], 170, f"Unexpected top-left overlay at {pt} in {path.name}")

            # Bottom-left area (where JAYARAJ T / footer tags used to sit) must remain clean dark background.
            for path in (slide1_dark, poster_dark):
                with Image.open(path) as img:
                    bright_pixels = sum(
                        1
                        for y in range(1286, 1324)
                        for x in range(68, 280)
                        if max(img.getpixel((x, y))) > 80
                    )
                    self.assertEqual(bright_pixels, 0, f"Unexpected bottom-left watermark pixels in {path.name}")


if __name__ == "__main__":
    unittest.main()
