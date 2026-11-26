"""Offline tests for content generation; no API or publishing calls."""
from __future__ import annotations
import json, tempfile, unittest
from pathlib import Path
from PIL import Image
import generate_content as generator

class ContentGeneratorTests(unittest.TestCase):
    def valid_content(self):
        return {"linkedin":{"hook":"A useful opening hook.","body":"A practical post body.","cta":"What do you think?","hashtags":["DigitalMarketing","#Strategy"]},
            "instagram":{"caption":"A concise caption.","hashtags":["Marketing"],
                "slides":[{"headline":f"Slide {i}","body":f"Useful explanation for slide {i}."} for i in range(1,7)]}}

    def test_requires_exactly_six_slides(self):
        content=self.valid_content(); content["instagram"]["slides"].pop()
        with self.assertRaisesRegex(ValueError,"exactly six"): generator.validate_content(content)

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
        ])
        self.assertIn("witty", prompt["voice"])
        self.assertTrue(any("scroll-stopping hooks" in rule for rule in prompt["requirements"]))
        self.assertTrue(any("humor" in rule.lower() for rule in prompt["requirements"]))

    def test_selects_first_unused_topic(self):
        research={"status":"complete","topics":[{"title":"Topic A"},{"title":"Topic B"}]}
        selected=generator.select_topic(research,[{"topic_title":"topic a"}])
        self.assertEqual(selected["title"],"Topic B")

    def test_renders_six_1080_by_1350_pngs(self):
        with tempfile.TemporaryDirectory() as directory:
            for index,slide in enumerate(self.valid_content()["instagram"]["slides"],1):
                path=Path(directory)/f"slide_{index:02d}.png"
                generator.render_slide(slide,index,"Test topic",path)
                with Image.open(path) as image:
                    self.assertEqual(image.size,(1080,1350)); self.assertEqual(image.format,"PNG")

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
