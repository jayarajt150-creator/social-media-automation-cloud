"""Offline tests for Zapier publishing payload construction."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_content import (
    INSTAGRAM_PAGE_ID,
    build_instagram_payload,
    build_linkedin_payload,
    claim_and_persist_platform,
    make_write_arguments,
    persist_ledger_checkpoint,
    require_publishing_config,
)
from publishing_ledger import claim_platform, empty_ledger, load_ledger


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
                for i in range(1, 5)
            ],
        },
    }


class PublishContentTests(unittest.TestCase):
    def test_claim_is_persisted_before_any_provider_request(self):
        package = sample_package()
        with tempfile.TemporaryDirectory() as directory:
            ledger_path = Path(directory) / "publishing_ledger.json"
            with patch("publish_content.LEDGER_PATH", ledger_path), patch.dict(
                os.environ, {"GITHUB_ACTIONS": "false"},
            ):
                ledger = empty_ledger()
                fingerprint = claim_and_persist_platform(ledger, package, "linkedin")
                persisted = load_ledger(ledger_path)
                self.assertEqual(
                    persisted["items"][fingerprint]["platforms"]["linkedin"]["status"],
                    "in_progress",
                )
                with self.assertRaisesRegex(RuntimeError, "current status is in_progress"):
                    claim_platform(persisted, package, "linkedin")

    def test_github_actions_refuses_publishing_from_non_main_branch(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger_path = Path(directory) / "publishing_ledger.json"
            with patch("publish_content.LEDGER_PATH", ledger_path), patch.dict(
                os.environ,
                {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/feature/test"},
            ):
                with self.assertRaisesRegex(RuntimeError, "restricted to the main branch"):
                    persist_ledger_checkpoint(empty_ledger())
                self.assertFalse(ledger_path.exists())

    def test_github_checkpoint_commits_and_pushes_ledger_to_main(self):
        ledger_path = Path(__file__).resolve().parents[1] / "data" / "publishing" / "test_ledger_checkpoint.json"
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        calls = []

        def fake_run(arguments, **kwargs):
            calls.append(arguments)
            return subprocess.CompletedProcess(arguments, 1 if arguments[1:3] == ["diff", "--cached"] else 0)

        try:
            with patch("publish_content.LEDGER_PATH", ledger_path), patch.dict(
                os.environ, {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main"},
            ), patch("publish_content.subprocess.run", side_effect=fake_run):
                persist_ledger_checkpoint(empty_ledger())
            self.assertIn(["git", "push", "origin", "HEAD:refs/heads/main"], calls)
            self.assertIn("git", calls[0][0])
        finally:
            ledger_path.unlink(missing_ok=True)

    def test_linkedin_payload_contains_post_and_hashtags(self):
        payload = build_linkedin_payload(sample_package())
        self.assertIn("A clear hook", payload["comment"])
        self.assertIn("#Strategy", payload["comment"])
        self.assertEqual(payload["visibility__code"], "anyone")
        self.assertNotIn("content__submitted_image_url", payload)

    def test_linkedin_payload_attaches_poster_when_available(self):
        package = sample_package()
        package["source_topic"] = {
            "title": "AI in Marketing",
            "source_urls": ["https://example.com/ai-marketing"],
        }
        package["linkedin"]["cloudinary_asset"] = {
            "secure_url": "https://res.cloudinary.com/demo/image/upload/linkedin_poster.png",
        }
        payload = build_linkedin_payload(package)
        self.assertEqual(
            payload["content__submitted_image_url"],
            "https://res.cloudinary.com/demo/image/upload/linkedin_poster.png",
        )
        self.assertEqual(
            payload["content__submitted_url"],
            "https://res.cloudinary.com/demo/image/upload/linkedin_poster.png",
        )
        self.assertEqual(payload["content__title"], "A clear hook")
        self.assertEqual(payload["content__description"], "A useful insight.")

    def test_instagram_payload_contains_four_ordered_assets_and_account(self):
        payload = build_instagram_payload(sample_package())
        self.assertEqual(len(payload["media"]), 4)
        self.assertTrue(payload["media"][0].endswith("slide_1.png"))
        self.assertEqual(payload["instagramPageId"], INSTAGRAM_PAGE_ID)

    def test_instagram_requires_cloudinary_upload(self):
        package = sample_package()
        package["safety"]["cloudinary_uploaded"] = False
        with self.assertRaises(ValueError):
            build_instagram_payload(package)

    def test_instagram_requires_exactly_four_assets(self):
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

    def test_missing_connection_config_exits_before_zapier(self):
        cleared = {
            "LINKEDIN_CONNECTION_ID": "",
            "INSTAGRAM_CONNECTION_ID": "",
            "INSTAGRAM_PAGE_ID": "",
        }
        with patch.dict(os.environ, cleared, clear=False):
            with self.assertRaises(SystemExit):
                require_publishing_config()
        with patch.dict(
            os.environ,
            {
                "LINKEDIN_CONNECTION_ID": "li-conn",
                "INSTAGRAM_CONNECTION_ID": "ig-conn",
                "INSTAGRAM_PAGE_ID": "ig-page",
            },
            clear=False,
        ):
            config = require_publishing_config()
            self.assertEqual(config["LINKEDIN_CONNECTION_ID"], "li-conn")
            self.assertEqual(config["INSTAGRAM_CONNECTION_ID"], "ig-conn")
            self.assertEqual(config["INSTAGRAM_PAGE_ID"], "ig-page")


if __name__ == "__main__":
    unittest.main()
