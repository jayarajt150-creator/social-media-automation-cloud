"""Offline tests for content generation; no API or publishing calls."""
from __future__ import annotations
import json, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from PIL import Image
import generate_content as generator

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

    def test_selects_first_unused_topic_from_fresh_research(self):
        research = self.valid_research()
        selected=generator.select_topic(research,[{"topic_title":"topic a"}])
        self.assertEqual(selected["title"],"Topic B")

    def test_fresh_research_timestamp_is_accepted(self):
        now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
        research = self.valid_research((now - timedelta(hours=23, minutes=59)).isoformat())
        parsed = generator.validate_research_freshness(research, now=now)
        self.assertEqual(parsed, now - timedelta(hours=23, minutes=59))

    def test_rejects_research_older_than_max_age(self):
        now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
        research = self.valid_research((now - timedelta(days=8)).isoformat())
        with self.assertRaisesRegex(ValueError, "Research is stale"):
            generator.validate_research_freshness(research, now=now)

    def test_rejects_incomplete_research_even_with_recent_timestamp(self):
        research = self.valid_research()
        research["status"] = "collected_pending_analysis"
        with self.assertRaisesRegex(ValueError, "not marked complete"):
            generator.validate_research_freshness(research)

    def test_rejects_missing_research_timestamp(self):
        research = self.valid_research()
        research.pop("generated_at")
        with self.assertRaisesRegex(ValueError, "no generated_at"):
            generator.validate_research_freshness(research)

    def test_rejects_invalid_or_timezone_naive_timestamp(self):
        for timestamp in ("not-a-date", "2026-11-27T12:00:00"):
            with self.subTest(timestamp=timestamp):
                research = self.valid_research(timestamp)
                with self.assertRaises(ValueError):
                    generator.validate_research_freshness(research)

    def test_rejects_timestamp_too_far_in_the_future(self):
        now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
        research = self.valid_research((now + timedelta(minutes=11)).isoformat())
        with self.assertRaisesRegex(ValueError, "unexpectedly in the future"):
            generator.validate_research_freshness(research, now=now)

    def test_rejects_empty_topics_or_missing_sources(self):
        research = self.valid_research()
        research["topics"] = []
        with self.assertRaisesRegex(ValueError, "contains no topics"):
            generator.validate_research_freshness(research)
        research = self.valid_research()
        research["sources"] = []
        with self.assertRaisesRegex(ValueError, "no source records"):
            generator.validate_research_freshness(research)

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

if __name__=="__main__": unittest.main()
