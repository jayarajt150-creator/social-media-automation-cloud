"""Offline tests for Zapier publishing payload construction and checkpointing."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from publish_content import (
    LINKEDIN_SHARE_ACTION,
    LINKEDIN_SHARE_TOOL,
    LINKEDIN_UGC_IMAGE_ACTION,
    LINKEDIN_UGC_IMAGE_TOOL,
    PrePublishError,
    build_instagram_payload,
    build_linkedin_payload,
    claim_and_persist_platform,
    is_definite_pre_creation_error,
    linkedin_action_spec,
    make_write_arguments,
    parse_linkedin_upload_registration,
    persist_ledger_checkpoint,
    require_publishing_config,
    upsert_post_archive,
    validate_instagram_page_id,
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

    def test_github_checkpoint_commits_ledger_and_history_with_rebase_retry(self):
        ledger_path = ROOT / "data" / "publishing" / "test_ledger_checkpoint.json"
        history_path = ROOT / "data" / "publishing" / "test_history_checkpoint.json"
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        history_path.write_text("[]\n", encoding="utf-8")
        calls = []
        push_attempts = {"count": 0}

        def fake_run(arguments, **kwargs):
            calls.append(arguments)
            if arguments[1:3] == ["diff", "--cached"]:
                return subprocess.CompletedProcess(arguments, 1, "", "")
            if arguments[1:2] == ["push"]:
                push_attempts["count"] += 1
                if push_attempts["count"] == 1:
                    return subprocess.CompletedProcess(arguments, 1, "", "non-fast-forward")
            return subprocess.CompletedProcess(arguments, 0, "", "")

        try:
            with patch("publish_content.LEDGER_PATH", ledger_path), \
                 patch("publish_content.CONTENT_HISTORY_PATH", history_path), \
                 patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main"}), \
                 patch("publish_content.subprocess.run", side_effect=fake_run):
                persist_ledger_checkpoint(empty_ledger())
            self.assertIn(["git", "pull", "--rebase", "origin", "main"], calls)
            self.assertEqual(push_attempts["count"], 2)
            add_call = next(c for c in calls if c[1] == "add")
            self.assertIn("data/publishing/test_history_checkpoint.json", add_call)
        finally:
            ledger_path.unlink(missing_ok=True)
            history_path.unlink(missing_ok=True)

    def test_linkedin_payload_contains_post_and_hashtags(self):
        payload = build_linkedin_payload(sample_package())
        self.assertIn("A clear hook", payload["comment"])
        self.assertIn("#Strategy", payload["comment"])
        self.assertEqual(payload["visibility__code"], "anyone")
        self.assertNotIn("content__submitted_image_url", payload)

    def test_linkedin_default_mode_uses_native_image_action_without_link_card(self):
        from PIL import Image
        package = sample_package()
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".test_li_poster_") as directory:
            poster = Path(directory) / "linkedin_poster.png"
            Image.new("RGB", (1080, 1350), (16, 232, 147)).save(poster, format="PNG")
            package["linkedin"]["poster_path"] = poster.relative_to(ROOT).as_posix()

            action_key, tool_name = linkedin_action_spec(package)
            self.assertEqual(action_key, LINKEDIN_UGC_IMAGE_ACTION)
            self.assertEqual(tool_name, LINKEDIN_UGC_IMAGE_TOOL)

            payload = build_linkedin_payload(package)
            self.assertEqual(payload["_native_poster_path"], poster.relative_to(ROOT).as_posix())
            self.assertEqual(payload["visibility"], "PUBLIC")
            self.assertEqual(payload["title"], "A clear hook")
            self.assertNotIn("content__submitted_url", payload)
            self.assertNotIn("content__submitted_image_url", payload)

    def test_parse_linkedin_upload_registration(self):
        sample_resp = (
            '{"isError":false,"results":{"data":{'
            '"author":"urn:li:person:abc123",'
            '"asset":"urn:li:digitalmediaAsset:D5622AQTEST",'
            '"uploadUrl":"https://www.linkedin.com/dms-uploads/sp/v2/D5622AQTEST/uploaded-image/0?ut=token123"'
            '}}}\nAction run ID: run_12345.'
        )
        parsed = parse_linkedin_upload_registration(sample_resp)
        self.assertEqual(parsed["author"], "urn:li:person:abc123")
        self.assertEqual(parsed["asset"], "urn:li:digitalmediaAsset:D5622AQTEST")
        self.assertTrue(parsed["uploadUrl"].startswith("https://www.linkedin.com/dms-uploads/"))

    def test_linkedin_legacy_image_card_mode_sets_submitted_url(self):
        package = sample_package()
        package["source_topic"] = {
            "title": "AI in Marketing",
            "source_urls": ["https://example.com/ai-marketing"],
        }
        package["linkedin"]["cloudinary_asset"] = {
            "secure_url": "https://res.cloudinary.com/demo/image/upload/linkedin_poster.png",
        }
        with patch.dict(os.environ, {"LINKEDIN_POST_MODE": "image_card"}):
            action_key, tool_name = linkedin_action_spec(package)
            payload = build_linkedin_payload(package)
        self.assertEqual(action_key, LINKEDIN_SHARE_ACTION)
        self.assertEqual(tool_name, LINKEDIN_SHARE_TOOL)
        self.assertEqual(
            payload["content__submitted_image_url"],
            "https://res.cloudinary.com/demo/image/upload/linkedin_poster.png",
        )
        self.assertEqual(payload["content__submitted_url"], "https://example.com/ai-marketing")

    def test_linkedin_text_only_mode_omits_image_fields(self):
        package = sample_package()
        package["linkedin"]["cloudinary_asset"] = {
            "secure_url": "https://res.cloudinary.com/demo/image/upload/linkedin_poster.png",
        }
        with patch.dict(os.environ, {"LINKEDIN_POST_MODE": "text_only"}):
            action_key, tool_name = linkedin_action_spec(package)
            payload = build_linkedin_payload(package)
        self.assertEqual(action_key, LINKEDIN_SHARE_ACTION)
        self.assertEqual(tool_name, LINKEDIN_SHARE_TOOL)
        self.assertNotIn("image_url", payload)
        self.assertNotIn("content__submitted_image_url", payload)
        self.assertNotIn("content__submitted_url", payload)

    def test_instagram_payload_contains_four_ordered_assets_and_account(self):
        with patch.dict(os.environ, {"INSTAGRAM_PAGE_ID": "17841480650886012"}):
            payload = build_instagram_payload(sample_package())
        self.assertEqual(len(payload["media"]), 4)
        self.assertTrue(payload["media"][0].endswith("slide_1.png"))
        self.assertEqual(payload["instagramPageId"], "17841480650886012")

    def test_instagram_page_id_validation_rejects_uuid(self):
        with self.assertRaisesRegex(ValueError, "numeric"):
            validate_instagram_page_id("02cb3f55-3d8f-800b-b50d-256c33e8367e")
        self.assertEqual(validate_instagram_page_id("17841480650886012"), "17841480650886012")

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

    def test_missing_or_invalid_connection_config_exits_before_zapier(self):
        cleared = {
            "LINKEDIN_CONNECTION_ID": "",
            "INSTAGRAM_CONNECTION_ID": "",
            "INSTAGRAM_PAGE_ID": "",
        }
        with patch.dict(os.environ, cleared, clear=False):
            with self.assertRaises(SystemExit):
                require_publishing_config()

        bad_uuid = {
            "LINKEDIN_CONNECTION_ID": "li-conn",
            "INSTAGRAM_CONNECTION_ID": "ig-conn",
            "INSTAGRAM_PAGE_ID": "02cb3f55-3d8f-800b-b50d-256c33e8367e",
        }
        with patch.dict(os.environ, bad_uuid, clear=False):
            with self.assertRaises(SystemExit):
                require_publishing_config()

        valid = {
            "LINKEDIN_CONNECTION_ID": "li-conn",
            "INSTAGRAM_CONNECTION_ID": "ig-conn",
            "INSTAGRAM_PAGE_ID": "17841480650886012",
        }
        with patch.dict(os.environ, valid, clear=False):
            config = require_publishing_config()
            self.assertEqual(config["LINKEDIN_CONNECTION_ID"], "li-conn")
            self.assertEqual(config["INSTAGRAM_CONNECTION_ID"], "ig-conn")
            self.assertEqual(config["INSTAGRAM_PAGE_ID"], "17841480650886012")

    def test_pre_publish_error_and_pre_creation_detection(self):
        with self.assertRaises(PrePublishError):
            parse_linkedin_upload_registration('{"isError":false,"results":{}}')

        self.assertTrue(
            is_definite_pre_creation_error(
                '{"isError":true,"error":"Unsupported post request. Object with ID \'02cb\' does not exist"}',
                {"external_id": None, "permalink": None},
            )
        )
        self.assertFalse(
            is_definite_pre_creation_error(
                "Gateway Timeout 504",
                {"external_id": None, "permalink": None},
            )
        )
        self.assertFalse(
            is_definite_pre_creation_error(
                '{"error":"Unsupported post request. Object with ID \'x\'"}',
                {"external_id": "123", "permalink": None},
            )
        )

    def test_github_checkpoint_supports_state_worktree_and_skip_ci(self):
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".test_wt_") as wt_dir:
            ledger_path = ROOT / "data" / "publishing" / "test_wt_ledger.json"
            archive_path = ROOT / "data" / "publishing" / "test_wt_archive.json"
            archive_path.write_text('{"version":1,"items":[]}\n', encoding="utf-8")
            recorded = []

            def fake_run(arguments, **kwargs):
                recorded.append((arguments, kwargs.get("cwd")))
                if arguments[1:3] == ["diff", "--cached"]:
                    return subprocess.CompletedProcess(arguments, 1, "", "")
                return subprocess.CompletedProcess(arguments, 0, "", "")

            try:
                env = {
                    "GITHUB_ACTIONS": "true",
                    "GITHUB_REF": "refs/heads/main",
                    "PUBLISHING_STATE_WORKTREE": wt_dir,
                    "PUBLISHING_STATE_BRANCH": "publishing-state",
                }
                with patch("publish_content.LEDGER_PATH", ledger_path), \
                     patch("publish_content.POST_ARCHIVE_PATH", archive_path), \
                     patch.dict(os.environ, env), \
                     patch("publish_content.subprocess.run", side_effect=fake_run):
                    persist_ledger_checkpoint(empty_ledger())

                commit_cmd = next(cmd for cmd, _cwd in recorded if cmd[1] == "commit")
                self.assertIn("[skip ci]", " ".join(commit_cmd))
                push_cmd, push_cwd = next((cmd, cwd) for cmd, cwd in recorded if cmd[1] == "push")
                self.assertEqual(push_cmd[-1], "HEAD:refs/heads/publishing-state")
                self.assertEqual(Path(push_cwd).resolve(), Path(wt_dir).resolve())
            finally:
                ledger_path.unlink(missing_ok=True)
                archive_path.unlink(missing_ok=True)

    def test_upsert_post_archive_persists_copy_and_cloudinary_urls(self):
        pkg = sample_package()
        pkg["generated_at"] = "2026-12-14T11:30:00+00:00"
        pkg["theme"] = "emerald_editorial"
        pkg["source_topic"] = {
            "title": "Test Archived Topic",
            "content_pillar": "AI NEWS",
            "source_urls": ["https://example.com/news/test-archived-topic"],
        }
        pkg["linkedin"]["cloudinary_asset"] = {
            "secure_url": "https://res.cloudinary.com/demo/image/upload/poster.png"
        }
        pkg["instagram"]["slides"] = [{"headline": "H1", "body": "B1"}]

        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "post_archive.json"
            upsert_post_archive(pkg, archive_path)
            upsert_post_archive(pkg, archive_path)  # idempotent upsert
            import json
            saved = json.loads(archive_path.read_text(encoding="utf-8"))
            self.assertEqual(len(saved["items"]), 1)
            item = saved["items"][0]
            self.assertEqual(item["topic"], "Test Archived Topic")
            self.assertEqual(item["content_pillar"], "AI NEWS")
            self.assertEqual(len(item["instagram"]["slide_urls"]), 4)
            self.assertTrue(item["linkedin"]["poster_url"].endswith("poster.png"))


if __name__ == "__main__":
    unittest.main()
