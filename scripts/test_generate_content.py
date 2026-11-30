"""Offline tests for content generation; no API or publishing calls."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import generate_content as generator


def valid_topic():
    return {
        "content_pillar": "AI and automation",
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
        return {"linkedin":{"hook":"A useful opening hook.","body":"A practical post body.","cta":"What do you think?","hashtags":["DigitalMarketing","#Strategy"]},
            "instagram":{"caption":"A concise caption.","hashtags":["Marketing"],
                "slides":[{"headline":f"Slide {i}","body":f"Useful explanation for slide {i}."} for i in range(1,5)]}}

    def test_requires_exactly_four_slides(self):
        content=self.valid_content(); content["instagram"]["slides"].pop()
        with self.assertRaisesRegex(ValueError,"exactly four"): generator.validate_content(content)

    def test_normalizes_hashtags(self):
        normalized=generator.validate_content(self.valid_content())
        self.assertEqual(normalized["linkedin"]["hashtags"],["#DigitalMarketing","#Strategy"])

    def test_generation_prompt_uses_requested_content_pillars_and_tone(self):
        prompt = json.loads(generator.build_prompt({"title": "Test topic"}))
        self.assertEqual(prompt["content_preferences"], [
            "Digital marketing and SEO",
            "AI tools and automation",
            "Social media marketing",
            "Business growth and entrepreneurship",
            "Personal branding and marketing insights",
            "X (Twitter) for real‑time marketing buzz",
            "New famous game releases and features",
            "New popular movies and audience reviews",
            "Current social media trends",
        ])
        self.assertIn("witty", prompt["voice"])
        self.assertTrue(any("scroll-stopping hooks" in rule for rule in prompt["requirements"]))
        self.assertTrue(any("humor" in rule.lower() for rule in prompt["requirements"]))

    def valid_research(self, generated_at=None):
        timestamp = generated_at or datetime.now(timezone.utc).isoformat()
        return {
            "status": "complete",
            "generated_at": timestamp,
            "candidate_count": 2,
            "sources": [{"title": "Source A", "url": "https://example.com/a"}],
            "topics": [{"title": "Topic A"}, {"title": "Topic B"}],
        }

    def test_renders_four_1080_by_1350_pngs(self):
        with tempfile.TemporaryDirectory() as directory:
            for index,slide in enumerate(self.valid_content()["instagram"]["slides"],1):
                path=Path(directory)/f"slide_{index:02d}.png"
                generator.render_slide(slide,index,"Test topic",path)
                with Image.open(path) as image:
                    self.assertEqual(image.size,(1080,1350)); self.assertEqual(image.format,"PNG")

    def test_renders_cover_slide_with_photo_and_emerald_highlight(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "slide_01.png"
            fake_photo = Image.new("RGB", (1200, 900), (40, 100, 180))
            slide = {
                "headline": "Claude just released an insane update for desktop apps",
                "highlight": "insane update",
                "body": "Build and run apps directly on Mac and Windows.",
            }
            generator.render_slide(slide, 1, "Claude Update", path, pillar="AI tools and automation", cover_image=fake_photo)
            with Image.open(path) as image:
                self.assertEqual(image.size, (1080, 1350))
                self.assertEqual(image.format, "PNG")

    def test_renders_dedicated_linkedin_poster(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "linkedin_poster.png"
            fake_photo = Image.new("RGB", (1200, 900), (40, 100, 180))
            generator.render_linkedin_poster(
                headline="AI is reshaping marketing workflows across the industry",
                body="Focus on high-leverage strategy and automation rather than repetitive output.",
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

    def test_extract_og_image_url_parses_meta_tags(self):
        html = '<html><head><meta property="og:image" content="/images/hero.jpg"></head></html>'
        self.assertEqual(
            generator.extract_og_image_url(html, "https://example.com/post"),
            "https://example.com/images/hero.jpg",
        )

    def test_validate_content_preserves_optional_highlight_and_cover_prompt(self):
        content = self.valid_content()
        content["instagram"]["cover_image_prompt"] = "Moody studio portrait of a marketer at a desk"
        content["instagram"]["slides"][0]["highlight"] = "Slide 1"
        normalized = generator.validate_content(content)
        self.assertEqual(normalized["instagram"]["cover_image_prompt"], "Moody studio portrait of a marketer at a desk")
        self.assertEqual(normalized["instagram"]["slides"][0]["highlight"], "Slide 1")

    def test_gemini_parser_ignores_thought_parts(self):
        expected = self.valid_content()
        response = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": "Internal reasoning is not the requested output.", "thought": True},
            {"text": json.dumps(expected)}
        ]}}]}
        self.assertEqual(generator.parse_gemini_response(response), expected)

    def test_gemini_parser_accepts_markdown_fenced_json(self):
        expected = self.valid_content()
        fence = chr(96) * 3
        response = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": "Here is the result:\n" + fence + "json\n" + json.dumps(expected) + "\n" + fence}
        ]}}]}
        self.assertEqual(generator.parse_gemini_response(response), expected)

    def test_gemini_parser_reports_truncated_output(self):
        response = {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [
            {"text": '{"linkedin":'}
        ]}}]}
        with self.assertRaisesRegex(ValueError, "MAX_TOKENS.*cut off"):
            generator.parse_gemini_response(response)

    def test_no_publishing_methods_exist(self):
        self.assertFalse(hasattr(generator,"publish_to_linkedin"))
        self.assertFalse(hasattr(generator,"publish_to_instagram"))

    def test_dry_run_main_exits_zero(self):
        with tempfile.TemporaryDirectory(dir=generator.ROOT, prefix=".test_dry_run_") as directory:
            temp = Path(directory)
            content_file = temp / "latest_content.json"
            history_file = temp / "content_history.json"
            carousel_dir = temp / "carousel"
            real_content = generator.CONTENT_FILE.read_bytes() if generator.CONTENT_FILE.exists() else None
            real_history = generator.CONTENT_HISTORY_FILE.read_bytes() if generator.CONTENT_HISTORY_FILE.exists() else None
            with patch.object(sys, "argv", ["generate_content.py", "--dry-run"]), \
                 patch.object(generator, "CONTENT_FILE", content_file), \
                 patch.object(generator, "CONTENT_HISTORY_FILE", history_file), \
                 patch.object(generator, "CAROUSEL_DIR", carousel_dir):
                result = generator.main()
            self.assertEqual(result, 0)
            self.assertEqual(
                real_content,
                generator.CONTENT_FILE.read_bytes() if generator.CONTENT_FILE.exists() else None,
            )
            self.assertEqual(
                real_history,
                generator.CONTENT_HISTORY_FILE.read_bytes() if generator.CONTENT_HISTORY_FILE.exists() else None,
            )

    def test_scheduled_run_requires_gemini_secrets(self):
        env = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GEMINI_MODEL")}
        with patch.object(sys, "argv", ["generate_content.py"]), \
             patch.dict(os.environ, env, clear=True), \
             patch.object(generator, "_post_gemini") as mock_post:
            with self.assertRaisesRegex(ValueError, "GEMINI_API_KEY"):
                generator.main()
            mock_post.assert_not_called()

    def test_select_topic_rejects_duplicate_title(self):
        history = [{"topic_title": "Same Title", "status": "generated_not_published", "generated_at": "2026-01-01T00:00:00+00:00"}]
        topic = valid_topic()
        topic["title"] = "same title!"
        with patch.object(generator, "_post_gemini", return_value=topic):
            with self.assertRaises(ValueError):
                generator.select_topic(history, "k", "m")

    def test_select_topic_rejects_non_https_source(self):
        topic = valid_topic()
        topic["source_urls"] = ["http://example.com/x"]
        with patch.object(generator, "_post_gemini", return_value=topic):
            with self.assertRaises(ValueError):
                generator.select_topic([], "k", "m")

    def test_topic_prompt_requires_caveats(self):
        prompt = generator.build_topic_prompt([])
        self.assertIn("caveats must be a non-empty sentence", prompt)

    def test_poster_body_fits_card(self):
        def _body_pixels_below_card(img):
            body_fill = (209, 213, 219)  # theme["body"] #D1D5DB
            found = 0
            for y in range(1221, 1242):
                for x in range(90, 990):
                    if img.getpixel((x, y)) == body_fill:
                        found += 1
            return found

        with tempfile.TemporaryDirectory(dir=generator.ROOT) as directory:
            # ~900 chars, multiple sentences: body text must not be drawn below card bottom y=1220.
            output = Path(directory) / "poster.png"
            long_body = " ".join(["This is a complete sentence for testing layout fit."] * 20)
            self.assertGreaterEqual(len(long_body), 900)
            generator.render_linkedin_poster(
                headline="A clear headline for the poster",
                body=long_body,
                topic_title="Test topic",
                output=output,
                pillar="DIGITAL STRATEGY",
            )
            with Image.open(output) as image:
                self.assertEqual(_body_pixels_below_card(image), 0)
                footer_band = image.crop((72, 1242, 500, 1275))
                self.assertTrue(any(p == (16, 232, 147) for p in footer_band.getdata()))

            # First sentence alone too long: font shrinks further and card is never left empty.
            output2 = Path(directory) / "poster_long_sentence.png"
            one_sentence = ("This is one very long sentence that keeps going with extra detail " * 18).strip() + "."
            generator.render_linkedin_poster(
                headline="A clear headline for the poster",
                body=one_sentence,
                topic_title="Test topic",
                output=output2,
                pillar="DIGITAL STRATEGY",
            )
            with Image.open(output2) as image:
                self.assertEqual(_body_pixels_below_card(image), 0)
                card_area = image.crop((108, 900, 972, 1215))
                self.assertTrue(any(sum(p) > 300 for p in card_area.getdata()))

    def test_build_prompt_has_body_length_rule(self):
        prompt = generator.build_prompt({})
        self.assertIn("under 900 characters", prompt)

    def test_dry_run_demo_has_no_practical_lesson_line(self):
        body = generator.demo_content({})["linkedin"]["body"]
        self.assertNotIn("The practical lesson", body)

if __name__=="__main__": unittest.main()
