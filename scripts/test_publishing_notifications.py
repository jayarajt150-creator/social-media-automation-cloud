"""Offline tests for post-response parsing and publishing notifications."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from publishing_notifications import (
    extract_publication_metadata,
    format_research_alert,
    format_status_summary,
    latest_platform_statuses,
    load_research_status,
    send_webhook,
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

    def test_detects_provider_errors_even_when_json_is_returned(self):
        metadata = extract_publication_metadata(
            '{"success":false,"error":{"message":"Permissions error"}}',
            "linkedin",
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
                        "instagram": {"status": "submitted", "updated_at": "2026-11-26T10:02:00+00:00",
                                      "external_id": "ig-123"},
                    },
                },
            }
        }
        latest = latest_platform_statuses(ledger)
        self.assertEqual(latest["linkedin"]["status"], "unknown")
        self.assertEqual(latest["instagram"]["external_id"], "ig-123")
        self.assertEqual(latest["linkedin"]["source_topic"], "New post")

    def test_daily_summary_includes_both_platforms_and_returned_links(self):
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
                            "status": "submitted",
                            "updated_at": "2026-11-27T10:01:00+00:00",
                            "external_id": "ig-456",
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
        self.assertIn("Instagram: SUBMITTED", message)
        self.assertIn("urn:li:share:123", message)
        self.assertIn("https://www.linkedin.com/feed/update/urn:li:share:123/", message)
        self.assertIn("ig-456", message)

    def test_webhook_sends_text_and_content_compatible_payload(self):
        class FakeResponse:
            status = 204
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        with patch("publishing_notifications.urllib.request.urlopen", return_value=FakeResponse()) as mocked:
            delivered = send_webhook("Status message", event="publishing_daily_summary",
                                     webhook_url="https://hooks.example.test/abc")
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
        workflow_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "publishing-summary.yml"
        workflow = workflow_path.read_text(encoding="utf-8")
        self.assertNotIn("\\" + "$" + "{{", workflow)
        self.assertIn("$" + "{{ secrets.PUBLISHING_ALERT_WEBHOOK_URL }}", workflow)
        self.assertIn("$" + "{{ github.run_id }}", workflow)

    def test_daily_research_workflow_has_failure_alert_and_valid_expressions(self):
        workflow_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "daily-research.yml"
        workflow = workflow_path.read_text(encoding="utf-8")
        self.assertNotIn("\\" + "$" + "{{", workflow)
        self.assertIn("$" + "{{ secrets.PUBLISHING_ALERT_WEBHOOK_URL }}", workflow)
        self.assertIn("--research-failure-alert", workflow)
        self.assertIn("--research-run-summary", workflow)

    def test_load_research_status_detects_fresh_and_stale_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "research.json"
            cache_path.write_text(json.dumps({
                "generated_at": "2026-11-27T03:30:00+00:00",
                "status": "complete",
                "topics": [{"title": "Topic 1"}, {"title": "Topic 2"}],
            }), encoding="utf-8")

            fresh = load_research_status(
                cache_path,
                now=datetime(2026, 11, 27, 15, 30, tzinfo=timezone.utc),
            )
            self.assertTrue(fresh["ok"])
            self.assertEqual(fresh["status"], "ok")
            self.assertEqual(fresh["topic_count"], 2)

            stale = load_research_status(
                cache_path,
                now=datetime(2026, 11, 28, 15, 30, tzinfo=timezone.utc),
            )
            self.assertFalse(stale["ok"])
            self.assertEqual(stale["status"], "stale")
            self.assertEqual(stale["age_hours"], 36.0)

    def test_daily_summary_flags_stale_or_missed_daily_research(self):
        message = format_status_summary(
            {"items": {}},
            now=datetime(2026, 11, 28, 15, 30, tzinfo=timezone.utc),
            research_status={
                "ok": False,
                "status": "stale",
                "detail": "Last updated 2026-11-27T03:30:00+00:00 (36.0h ago; exceeds 24h limit).",
            },
        )
        self.assertIn("Daily research: STALE/MISSED", message)
        self.assertIn("36.0h ago", message)

    def test_format_research_alert_includes_error_and_run_url(self):
        message = format_research_alert(
            heading="Daily research workflow failure",
            status="failed",
            research_status={"ok": True, "status": "ok", "detail": "Last updated 2026-11-27T16:49:14+00:00 (2 topics)."},
            error_detail="Research failed: RuntimeError: All configured Gemini models failed.",
            now=datetime(2026, 11, 28, 3, 35, tzinfo=timezone.utc),
            run_url="https://github.com/example/repo/actions/runs/123",
        )
        self.assertIn("Daily research workflow failure", message)
        self.assertIn("Status: FAILED", message)
        self.assertIn("All configured Gemini models failed.", message)
        self.assertIn("https://github.com/example/repo/actions/runs/123", message)

    def test_step_summary_writes_markdown_to_github_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "summary.md"
            with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(path)}):
                write_github_step_summary("## Publishing status")
            self.assertIn("Publishing status", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
