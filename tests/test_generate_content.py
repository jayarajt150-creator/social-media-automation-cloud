"""Offline tests for content generation; no API or publishing calls."""
from __future__ import annotations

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


def valid_topic():
    return {
        "content_pillar": "AI tools and automation",
        "title": "How AI changes content workflows",
        "why_now": "Teams are adopting AI tools faster than their processes can adapt.",
        "key_takeaways": [
            "Use AI for drafts, not final judgment.",
            "Keep human review where trust matters.",
        ],
        "suggested_angle": "Show where AI helps and where humans still win.",
        "hook": "AI can write fast, but it still needs a grown-up in the room.",
        "caveats": "Verify claims and match the tool to the task.",
        "source_urls": [],
    }


class ContentGeneratorTests(unittest.TestCase):
    def valid_content(self):
        return {
            "linkedin": {
                "hook": "A useful opening hook",
                "highlight": "opening hook",
                "body": "First crisp paragraph.\n\nSecond practical paragraph.",
                "cta": "What do you think?",
                "hashtags": ["DigitalMarketing", "#Strategy"],
            },
            "instagram": {
                "caption": "A concise caption.",
                "hashtags": ["Marketing"],
                "slides": [
                    {"headline": f"Slide {i}", "body": f"Useful explanation for slide {i}."}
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
        self.assertEqual(normalized["linkedin"]["hashtags"], ["#DigitalMarketing", "#Strategy"])
        self.assertEqual(normalized["linkedin"]["highlight"], "opening hook")

    def test_generation_prompt_uses_requested_content_pillars_and_tone(self):
        prompt = json.loads(generator.build_prompt({"title": "Test topic"}))
        self.assertEqual(prompt["content_preferences"], generator.CONTENT_PREFERENCES)
        self.assertIn("Creator economy and content monetization", prompt["content_preferences"])
        self.assertIn("Viral ad campaigns and brand teardowns", prompt["content_preferences"])
        self.assertIn("witty", prompt["voice"])
        self.assertTrue(any("scroll-stopping hooks" in rule for rule in prompt["requirements"]))

    def test_topic_prompt_includes_content_preferences_caveats_and_rotation(self):
        prompt = generator.build_topic_prompt(
            ["Old Title"], recent_pillars=["AI tools and automation", "Digital marketing and SEO"]
        )
        self.assertIn("caveats must be a non-empty sentence", prompt)
        self.assertIn("Today's priority pillars", prompt)
        self.assertIn("New famous game releases and features", prompt)
        self.assertIn("- Old Title", prompt)

    def test_pick_preferred_pillars_avoids_recent_and_rotates_by_day(self):
        recent = ["AI tools and automation", "Digital marketing and SEO"]
        picks_day1 = generator.pick_preferred_pillars(recent, day_seed="2026-12-01")
        picks_day2 = generator.pick_preferred_pillars(recent, day_seed="2026-12-02")
        self.assertEqual(len(picks_day1), 3)
        for p in recent:
            self.assertNotIn(p, picks_day1)
        self.assertNotEqual(picks_day1, picks_day2)

    def test_daily_theme_varies_across_days_and_all_themes_render_cleanly(self):
        chosen = {
            generator.get_theme("Same Topic", day_seed=f"2026-12-{day:02d}")["name"]
            for day in range(1, 20)
        }
        self.assertGreaterEqual(len(chosen), 4)

        with tempfile.TemporaryDirectory() as directory:
            for theme in generator.EDITORIAL_THEMES:
                path = Path(directory) / f"cover_{theme['name']}.png"
                slide = {
                    "headline": "Why your best ad looks boring in the feed.",
                    "highlight": "looks boring",
                    "body": "Short cover subtitle.",
                }
                generator.render_slide(
                    slide, 1, "Brand Teardown", path, pillar="Viral ad campaigns", theme=theme
                )
                with Image.open(path) as image:
                    self.assertEqual(image.size, (1080, 1350))
                    # Verify soft blurred backdrop (never a solid flat neon circle)
                    center_px = image.getpixel((540, 260))
                    self.assertNotEqual(center_px, theme["accent_rgb"])

    def test_clean_display_headline_strips_trailing_period_only(self):
        self.assertEqual(generator._clean_display_headline("Bold headline."), "Bold headline")
        self.assertEqual(generator._clean_display_headline("Is SEO dead?"), "Is SEO dead?")
        self.assertEqual(generator._clean_display_headline("Big launch!"), "Big launch!")

    def test_format_category_badge_never_truncates_mid_word(self):
        self.assertEqual(
            generator.format_category_badge("Creator economy and content monetization"),
            "CREATOR ECONOMY",
        )
        custom = generator.format_category_badge(
            "Ultra Long Custom Digital Growth Category Name For Marketers", max_chars=26
        )
        self.assertLessEqual(len(custom), 26)
        self.assertEqual(custom, "ULTRA LONG CUSTOM DIGITAL")

    def test_renders_four_1080_by_1350_pngs(self):
        with tempfile.TemporaryDirectory() as directory:
            for index, slide in enumerate(self.valid_content()["instagram"]["slides"], 1):
                path = Path(directory) / f"slide_{index:02d}.png"
                generator.render_slide(slide, index, "Test topic", path)
                with Image.open(path) as image:
                    self.assertEqual(image.size, (1080, 1350))
                    self.assertEqual(image.format, "PNG")

    def test_renders_cover_slide_with_photo_and_accent_highlight(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "slide_01.png"
            fake_photo = Image.new("RGB", (1200, 900), (40, 100, 180))
            slide = {
                "headline": "Claude just released an insane update for desktop apps",
                "highlight": "insane update",
                "body": "Build and run apps directly on Mac and Windows.",
            }
            generator.render_slide(
                slide, 1, "Claude Update", path, pillar="AI tools and automation", cover_image=fake_photo
            )
            with Image.open(path) as image:
                self.assertEqual(image.size, (1080, 1350))
                self.assertEqual(image.format, "PNG")

    def test_renders_dedicated_linkedin_poster(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "linkedin_poster.png"
            fake_photo = Image.new("RGB", (1200, 900), (40, 100, 180))
            generator.render_linkedin_poster(
                headline="AI is reshaping marketing workflows across the industry",
                body="Focus on high-leverage strategy.\n\nSkip repetitive busywork.",
                topic_title="AI in Marketing",
                output=path,
                pillar="AI tools and automation",
                cover_image=fake_photo,
                highlight="reshaping marketing workflows",
            )
            with Image.open(path) as image:
                self.assertEqual(image.size, (1080, 1350))
                self.assertEqual(image.format, "PNG")

    def test_find_highlight_span_matches_requested_words_and_falls_back(self):
        words = ["CLAUDE", "JUST", "RELEASED", "AN", "INSANE", "UPDATE"]
        self.assertEqual(generator.find_highlight_span(words, "insane update"), (4, 5))
        fallback = generator.find_highlight_span(words, "not present")
        self.assertIsNotNone(fallback)

    def test_validate_content_preserves_optional_highlight_and_cover_prompt(self):
        content = self.valid_content()
        content["instagram"]["cover_image_prompt"] = "Moody studio portrait of a marketer at a desk"
        content["instagram"]["slides"][0]["highlight"] = "Slide 1"
        normalized = generator.validate_content(content)
        self.assertEqual(
            normalized["instagram"]["cover_image_prompt"],
            "Moody studio portrait of a marketer at a desk",
        )
        self.assertEqual(normalized["instagram"]["slides"][0]["highlight"], "Slide 1")

    def test_gemini_parser_ignores_thought_parts(self):
        expected = self.valid_content()
        response = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {
                    "parts": [
                        {"text": "Internal reasoning is not the requested output.", "thought": True},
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
                        {"web": {"uri": "https://developers.google.com/search/blog/example"}},
                        {"web": {"uri": "http://insecure.example/skip"}},
                    ]
                },
            }]
        }
        parsed = generator.parse_gemini_response(response)
        self.assertEqual(parsed["source_urls"], ["https://developers.google.com/search/blog/example"])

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
        fresh["title"] = "A Brand New Topic"
        with patch.object(generator, "_post_gemini", side_effect=[dup, fresh]) as mocked:
            chosen = generator.select_topic(history, "k", "m", max_attempts=2)
        self.assertEqual(chosen["title"], "A Brand New Topic")
        self.assertEqual(mocked.call_count, 2)

    def test_select_topic_deduplicates_against_publishing_ledger(self):
        ledger = {"items": {"abc": {"source_topic": "Already Published Topic"}}}
        dup = valid_topic()
        dup["title"] = "already published topic!"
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
        self.assertTrue(mocked.call_args_list[0].kwargs["use_search_grounding"])
        self.assertFalse(mocked.call_args_list[1].kwargs["use_search_grounding"])

    def test_poster_body_fits_card(self):
        def _body_pixels_below_card(img):
            body_fill = (226, 232, 240)  # NEWS_THEME["body"] #E2E8F0
            found = 0
            for y in range(1222, 1244):
                for x in range(90, 990):
                    if img.getpixel((x, y)) == body_fill:
                        found += 1
            return found

        with tempfile.TemporaryDirectory(dir=generator.ROOT) as directory:
            output = Path(directory) / "poster.png"
            long_body = " ".join(["This is a complete sentence for testing layout fit."] * 20)
            self.assertGreaterEqual(len(long_body), 900)
            generator.render_linkedin_poster(
                headline="A clear headline for the poster",
                body=long_body,
                topic_title="Test topic",
                output=output,
                pillar="DIGITAL STRATEGY",
                theme=generator.NEWS_THEME,
            )
            with Image.open(output) as image:
                self.assertEqual(_body_pixels_below_card(image), 0)
                footer_band = image.crop((72, 1245, 500, 1280))
                self.assertTrue(any(p == (16, 232, 147) for p in _pixel_data(footer_band)))

            output2 = Path(directory) / "poster_long_sentence.png"
            one_sentence = ("This is one very long sentence that keeps going with extra detail " * 18).strip() + "."
            generator.render_linkedin_poster(
                headline="A clear headline for the poster",
                body=one_sentence,
                topic_title="Test topic",
                output=output2,
                pillar="DIGITAL STRATEGY",
                theme=generator.NEWS_THEME,
            )
            with Image.open(output2) as image:
                self.assertEqual(_body_pixels_below_card(image), 0)
                card_area = image.crop((108, 860, 972, 1215))
                self.assertTrue(any(sum(p) > 300 for p in _pixel_data(card_area)))

    def test_build_prompt_has_body_length_and_paragraph_rules(self):
        prompt = generator.build_prompt({})
        self.assertIn("350 to 700 characters", prompt)
        self.assertIn("paragraph", prompt.lower())

    def test_dry_run_demo_has_no_practical_lesson_line(self):
        body = generator.demo_content({})["linkedin"]["body"]
        self.assertNotIn("The practical lesson", body)


if __name__ == "__main__":
    unittest.main()
