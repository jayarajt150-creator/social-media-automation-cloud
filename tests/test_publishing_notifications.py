"""Offline tests for post-response parsing and publishing notifications."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from publishing_notifications import (
    count_unresolved_entries,
    extract_publication_metadata,
    format_approval_preview,
    format_status_summary,
    latest_platform_statuses,
    send_webhook,
    verify_submitted_posts,
    write_github_step_summary,
)


class PublishingNotificationTests(unittest.TestCase):
    def test_extracts_linkedin_post_id_and_permalink_from_returned_url(self):
        response = json.dumps({
            "results": [{
                "url": "https://www.linkedin.com/feed/update/urn:li:share:7531773315422806016/"
            }]
        })
        metadata = extract_publication_metadata(response, "linkedin")
        self.assertEqual(metadata["external_id"], "urn:li:share:7531773315422806016")
        self.assertEqual(
            metadata["permalink"],
            "https://www.linkedin.com/feed/update/urn:li:share:7531773315422806016/",
        )
        self.assertFalse(metadata["provider_error"])

    def test_extracts_instagram_media_id_when_permalink_is_not_returned(self):
        metadata = extract_publication_metadata(
            '{"results":[{"id":"18065989619557253"}]}',
            "instagram",
        )
        self.assertEqual(metadata["external_id"], "18065989619557253")
        self.assertIsNone(metadata["permalink"])

    def test_prefers_provider_post_id_over_outer_zapier_request_id(self):
        response = (
            '{"request":{"id":"zapier-request-123"},'
            '"results":[{"id":"instagram-media-456"}]}'
        )
        metadata = extract_publication_metadata(response, "instagram")
        self.assertEqual(metadata["external_id"], "instagram-media-456")

    def test_rejects_unrelated_urls_as_post_permalinks(self):
        metadata = extract_publication_metadata(
            '{"results":[{"id":"123","url":"https://example.com/not-the-post"}]}',
            "instagram",
        )
        self.assertEqual(metadata["external_id"], "123")
        self.assertIsNone(metadata["permalink"])

    def test_detects_provider_errors_even_alongside_data_container(self):
        metadata = extract_publication_metadata(
            '{"success":false,"error":"Auth expired","data":{"code":401}}',
            "linkedin",
        )
        self.assertTrue(metadata["provider_error"])

    def test_detects_is_error_boolean_flag(self):
        metadata = extract_publication_metadata(
            '{"isError":true,"error":"Invalid Page ID"}',
            "instagram",
        )
        self.assertTrue(metadata["provider_error"])

    def test_extracts_json_embedded_in_mcp_text(self):
        metadata = extract_publication_metadata(
            'Provider result: {"results":[{"id":"456"}]}',
            "instagram",
        )
        self.assertEqual(metadata["external_id"], "456")

    def test_latest_platform_statuses_ignores_pending_and_selects_newest(self):
        ledger = {
            "items": {
                "old": {
                    "source_topic": "Old post",
                    "generated_at": "2026-11-25T10:00:00+00:00",
                    "platforms": {
                        "linkedin": {"status": "submitted", "updated_at": "2026-11-25T10:00:00+00:00"},
                        "instagram": {"status": "pending"},
                    },
                },
                "new": {
                    "source_topic": "New post",
                    "generated_at": "2026-11-26T10:00:00+00:00",
                    "platforms": {
                        "linkedin": {"status": "unknown", "updated_at": "2026-11-26T10:01:00+00:00"},
                        "instagram": {
                            "status": "submitted",
                            "updated_at": "2026-11-26T10:02:00+00:00",
                            "external_id": "ig-123",
                        },
                    },
                },
            }
        }
        latest = latest_platform_statuses(ledger)
        self.assertEqual(latest["linkedin"]["status"], "unknown")
        self.assertEqual(latest["instagram"]["external_id"], "ig-123")
        self.assertEqual(latest["linkedin"]["source_topic"], "New post")
        self.assertEqual(count_unresolved_entries(ledger), 1)

    def test_daily_summary_includes_both_platforms_and_unresolved_warning(self):
        ledger = {
            "items": {
                "one": {
                    "source_topic": "Useful topic",
                    "platforms": {
                        "linkedin": {
                            "status": "submitted",
                            "updated_at": "2026-11-27T10:00:00+00:00",
                            "external_id": "urn:li:share:123",
                            "permalink": "https://www.linkedin.com/feed/update/urn:li:share:123/",
                        },
                        "instagram": {
                            "status": "unknown",
                            "updated_at": "2026-11-27T10:01:00+00:00",
                            "error": "Timeout",
                        },
                    },
                }
            }
        }
        message = format_status_summary(
            ledger,
            now=datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc),
        )
        self.assertIn("LinkedIn: SUBMITTED", message)
        self.assertIn("Instagram: UNKNOWN", message)
        self.assertIn("urn:li:share:123", message)
        self.assertIn("1 ledger attempt(s)", message)
        self.assertNotIn("Daily research:", message)

    def test_webhook_sends_text_and_content_compatible_payload(self):
        class FakeResponse:
            status = 204
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        with patch("publishing_notifications.urllib.request.urlopen", return_value=FakeResponse()) as mocked:
            delivered = send_webhook(
                "Status message",
                event="publishing_daily_summary",
                webhook_url="https://hooks.example.test/abc",
            )
        self.assertTrue(delivered)
        request = mocked.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["text"], "Status message")
        self.assertEqual(payload["content"], "Status message")
        self.assertEqual(payload["event"], "publishing_daily_summary")

    def test_webhook_selects_slack_and_discord_payload_shapes(self):
        class FakeResponse:
            status = 204
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        cases = (
            ("https://hooks.slack.com/services/test", "text"),
            ("https://discord.com/api/webhooks/test", "content"),
        )
        for url, expected_key in cases:
            with self.subTest(url=url), patch(
                "publishing_notifications.urllib.request.urlopen",
                return_value=FakeResponse(),
            ) as mocked:
                self.assertTrue(send_webhook("Platform alert", event="publishing_failure", webhook_url=url))
                payload = json.loads(mocked.call_args.args[0].data.decode("utf-8"))
                self.assertEqual(payload, {expected_key: "Platform alert"})

    def test_webhook_requires_https(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            send_webhook("Status", event="test", webhook_url="http://example.test/hook")

    def test_daily_workflow_uses_real_github_expression_markers(self):
        workflow_path = ROOT / ".github" / "workflows" / "publishing-summary.yml"
        workflow = workflow_path.read_text(encoding="utf-8")
        self.assertNotIn("\\" + "$" + "{{", workflow)
        self.assertIn("$" + "{{ secrets.PUBLISHING_ALERT_WEBHOOK_URL }}", workflow)
        self.assertIn("$" + "{{ github.run_id }}", workflow)

    def test_step_summary_writes_markdown_to_github_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "summary.md"
            with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(path)}):
                write_github_step_summary("## Publishing status")
            self.assertIn("Publishing status", path.read_text(encoding="utf-8"))

    def test_format_approval_preview_includes_copy_and_instruction(self):
        pkg = {
            "source_topic": {
                "title": "OpenAI ships faster reasoning model",
                "content_pillar": "AI RELEASES",
                "source_urls": ["https://openai.com/index/faster-model"],
            },
            "linkedin": {
                "hook": "Faster reasoning arrives today",
                "body": "Concrete benchmark numbers.",
                "cloudinary_asset": {"secure_url": "https://res.cloudinary.com/demo/poster.png"},
            },
            "instagram": {
                "caption": "Key update. Source: OpenAI",
                "cloudinary_assets": [{"slide": 1, "secure_url": "https://res.cloudinary.com/demo/s1.png"}],
            },
        }
        preview = format_approval_preview(pkg, run_url="https://github.com/example/runs/1")
        self.assertIn("Approval requested", preview)
        self.assertIn("OpenAI ships faster reasoning model", preview)
        self.assertIn("https://res.cloudinary.com/demo/s1.png", preview)
        self.assertIn("approval_mode=approve_pending", preview)

    def test_verify_submitted_posts_marks_reachable_permalink(self):
        class FakeResp:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        ledger = {
            "items": {
                "fp1": {
                    "source_topic": "Test",
                    "platforms": {
                        "linkedin": {
                            "status": "submitted",
                            "permalink": "https://www.linkedin.com/feed/update/urn:li:share:123/",
                        }
                    },
                }
            }
        }
        with patch("publishing_notifications.urllib.request.urlopen", return_value=FakeResp()):
            verified = verify_submitted_posts(ledger, auto_promote=True)
        self.assertEqual(verified, 1)
        state = ledger["items"]["fp1"]["platforms"]["linkedin"]
        self.assertEqual(state["status"], "succeeded")
        self.assertEqual(state["verification"], "http_permalink_reachable")


if __name__ == "__main__":
    unittest.main()
