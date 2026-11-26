"""Offline tests for Zapier publishing payload construction."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_content import (
    INSTAGRAM_PAGE_ID,
    build_instagram_payload,
    build_linkedin_payload,
    make_write_arguments,
)


def sample_package():
    return {
        "status": "generated_not_published",
        "safety": {"cloudinary_uploaded": True},
        "linkedin": {
            "hook": "A clear hook",
            "body": "A useful insight.",
            "cta": "What do you think?",
            "hashtags": ["#Marketing", "#Strategy"],
        },
        "instagram": {
            "caption": "A carousel caption",
            "hashtags": ["#Marketing"],
            "cloudinary_assets": [
                {
                    "slide": i,
                    "secure_url": f"https://res.cloudinary.com/demo/image/upload/slide_{i}.png",
                }
                for i in range(1, 7)
            ],
        },
    }


class PublishContentTests(unittest.TestCase):
    def test_linkedin_payload_contains_post_and_hashtags(self):
        payload = build_linkedin_payload(sample_package())
        self.assertIn("A clear hook", payload["comment"])
        self.assertIn("#Strategy", payload["comment"])
        self.assertEqual(payload["visibility__code"], "anyone")

    def test_instagram_payload_contains_six_ordered_assets_and_account(self):
        payload = build_instagram_payload(sample_package())
        self.assertEqual(len(payload["media"]), 6)
        self.assertTrue(payload["media"][0].endswith("slide_1.png"))
        self.assertEqual(payload["instagramPageId"], INSTAGRAM_PAGE_ID)

    def test_instagram_requires_cloudinary_upload(self):
        package = sample_package()
        package["safety"]["cloudinary_uploaded"] = False
        with self.assertRaises(ValueError):
            build_instagram_payload(package)

    def test_instagram_requires_exactly_six_assets(self):
        package = sample_package()
        package["instagram"]["cloudinary_assets"].pop()
        with self.assertRaises(ValueError):
            build_instagram_payload(package)

    def test_instagram_rejects_non_cloudinary_url(self):
        package = sample_package()
        package["instagram"]["cloudinary_assets"][0]["secure_url"] = "https://example.com/image.png"
        with self.assertRaises(ValueError):
            build_instagram_payload(package)

    def test_write_arguments_include_exact_action_and_connection(self):
        schema = {
            "type": "object",
            "properties": {
                "selected_api": {"type": "string"},
                "action": {"type": "string"},
                "tool_name": {"type": "string"},
                "params": {"type": "object"},
                "connection_id": {"type": "string"},
            },
            "required": ["selected_api", "action"],
        }
        args = make_write_arguments(
            schema,
            "LinkedInCLIAPI",
            "share",
            "linkedin_create_share_update",
            {"comment": "test"},
            "connection-123",
        )
        self.assertEqual(args["selected_api"], "LinkedInCLIAPI")
        self.assertEqual(args["action"], "share")
        self.assertEqual(args["tool_name"], "linkedin_create_share_update")
        self.assertEqual(args["params"], {"comment": "test"})
        self.assertEqual(args["connection_id"], "connection-123")


if __name__ == "__main__":
    unittest.main()
