"""Offline tests for authoritative research feeds, URL validation, and safe cache replacement."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import research


class ResearchPipelineTests(unittest.TestCase):
    def candidate_sources(self):
        return [
            {"title": "Source A", "url": "https://example.com/a"},
            {"title": "Source B", "url": "https://example.com/b"},
        ]

    def test_validate_topics_accepts_only_collected_source_urls(self):
        topics = research.validate_topics({
            "topics": [
                {"title": "Topic A", "source_urls": ["https://example.com/a"]},
                {"title": "Topic B", "source_urls": ["https://example.com/b"]},
                {"title": "Topic C", "source_urls": ["https://example.com/a", "https://example.com/b"]},
                {"title": "Topic D", "source_urls": ["https://example.com/a"]},
            ]
        }, self.candidate_sources())
        self.assertEqual(len(topics), 3)
        self.assertEqual(topics[0]["title"], "Topic A")

    def test_validate_topics_rejects_empty_or_invalid_results(self):
        for response in (
            {"topics": []},
            {"topics": "not-a-list"},
            {"topics": [{}]},
            {"topics": [None]},
        ):
            with self.subTest(response=response):
                with self.assertRaises(RuntimeError):
                    research.validate_topics(response, self.candidate_sources())

    def test_validate_topics_rejects_missing_or_empty_source_urls(self):
        for topic in (
            {"title": "No sources"},
            {"title": "Empty sources", "source_urls": []},
            {"title": "Wrong source type", "source_urls": "https://example.com/a"},
        ):
            with self.subTest(topic=topic):
                with self.assertRaisesRegex(RuntimeError, "source URL"):
                    research.validate_topics({"topics": [topic]}, self.candidate_sources())

    def test_validate_topics_discards_only_topic_with_invalid_citation(self):
        topics = research.validate_topics({
            "topics": [
                {"title": "Valid Topic A", "source_urls": ["https://example.com/a"]},
                {"title": "Hallucinated Topic", "source_urls": ["https://attacker.example/not-collected"]},
                {"title": "Valid Topic B", "source_urls": ["https://example.com/b"]},
            ]
        }, self.candidate_sources())
        self.assertEqual([t["title"] for t in topics], ["Valid Topic A", "Valid Topic B"])

    def test_validate_topics_discards_topic_when_any_source_url_is_invalid(self):
        topics = research.validate_topics({
            "topics": [
                {
                    "title": "Mixed Valid And Invalid",
                    "source_urls": ["https://example.com/a", "https://example.com/not-in-candidates"],
                },
                {"title": "Clean Topic", "source_urls": ["https://example.com/b"]},
            ]
        }, self.candidate_sources())
        self.assertEqual([t["title"] for t in topics], ["Clean Topic"])

    def test_request_validated_topics_retries_when_all_topics_fail_validation(self):
        responses = [
            {"topics": [{"title": "Bad", "source_urls": ["https://example.com/hallucinated"]}]},
            {"topics": [{"title": "Good", "source_urls": ["https://example.com/a"]}]},
        ]
        with patch.object(research, "gemini_research", side_effect=responses) as mocked:
            topics, used_model = research.request_validated_topics(
                "test-key",
                ["primary-model", "fallback-model"],
                self.candidate_sources(),
                [],
                validation_retries=1,
            )
        self.assertEqual(used_model, "primary-model")
        self.assertEqual([t["title"] for t in topics], ["Good"])
        self.assertEqual(mocked.call_count, 2)

    def test_request_validated_topics_falls_back_to_next_model_after_retries(self):
        responses = [
            {"topics": [{"title": "Bad 1", "source_urls": ["https://example.com/hallucinated"]}]},
            {"topics": [{"title": "Bad 2", "source_urls": ["https://example.com/hallucinated"]}]},
            {"topics": [{"title": "Good Fallback", "source_urls": ["https://example.com/b"]}]},
        ]
        with patch.object(research, "gemini_research", side_effect=responses) as mocked:
            topics, used_model = research.request_validated_topics(
                "test-key",
                ["primary-model", "fallback-model"],
                self.candidate_sources(),
                [],
                validation_retries=1,
            )
        self.assertEqual(used_model, "fallback-model")
        self.assertEqual([t["title"] for t in topics], ["Good Fallback"])
        self.assertEqual(mocked.call_count, 3)

    def test_validate_topics_rejects_url_not_in_candidates(self):
        invalid_urls = (
            "https://attacker.example/fake-source",
            "https://example.com/a?different=content",
            "javascript:alert(1)",
            "not-a-url",
            "https://user:password@example.com/a",
        )
        for url in invalid_urls:
            with self.subTest(url=url):
                with self.assertRaisesRegex(RuntimeError, "invalid source URL|not in the collected candidates"):
                    research.validate_topics(
                        {"topics": [{"title": "Topic", "source_urls": [url]}]},
                        self.candidate_sources(),
                    )

    def test_candidate_url_validation_accepts_only_absolute_http_urls(self):
        self.assertTrue(research.is_valid_http_url("https://example.com/article"))
        self.assertTrue(research.is_valid_http_url("http://example.com/article"))
        for url in ("", None, " /relative", "//example.com/path", "ftp://example.com/file",
                    "javascript:alert(1)", "https://user:pass@example.com/path", "https://example.com/has space"):
            with self.subTest(url=url):
                self.assertFalse(research.is_valid_http_url(url))

    def test_authoritative_feeds_cover_all_four_requested_publishers(self):
        feed_sources = {
            source
            for feeds in research.AUTHORITATIVE_FEEDS.values()
            for _url, source in feeds
        }
        self.assertTrue(any(source.startswith("Google Search Central") for source in feed_sources))
        self.assertIn("Meta for Business", feed_sources)
        self.assertIn("LinkedIn for Marketing Blog", feed_sources)
        self.assertIn("HubSpot Marketing Blog", feed_sources)

    def test_collect_lane_reads_authoritative_social_marketing_feeds(self):
        rss = b"""<?xml version="1.0"?>
        <rss version="2.0"><channel>
          <item><title>Official marketing update</title><link>https://example.com/official-update</link>
            <description>Official source details</description></item>
        </channel></rss>"""

        def fake_http_get(url, *args, **kwargs):
            if "hn.algolia.com" in url:
                return b'{"hits":[]}'
            return rss

        with patch.object(research, "http_get", side_effect=fake_http_get):
            items = research.collect_lane("Social media marketing", "social marketing")

        sources = {item["source"] for item in items}
        self.assertIn("Meta for Business", sources)
        self.assertIn("LinkedIn for Marketing Blog", sources)
        self.assertIn("HubSpot Marketing Blog", sources)

    def test_parse_rss_keeps_recent_items_and_skips_old_dated_items(self):
        recent_date = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
        old_date = (datetime.now(timezone.utc) - timedelta(days=31)).strftime("%a, %d %b %Y %H:%M:%S +0000")
        xml = f"""<?xml version="1.0"?>
        <rss version="2.0"><channel>
          <item><title>Recent official update</title><link>https://example.com/recent</link>
            <pubDate>{recent_date}</pubDate><description>Recent details</description></item>
          <item><title>Old official update</title><link>https://example.com/old</link>
            <pubDate>{old_date}</pubDate><description>Old details</description></item>
        </channel></rss>""".encode()
        items = research.parse_rss(xml, "Test Official Source", "Digital marketing and SEO")
        self.assertEqual([item["title"] for item in items], ["Recent official update"])
        self.assertIn("published_at", items[0])

    def test_atomic_write_replaces_all_staged_files_on_success(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "research.json"
            second = Path(directory) / "reports.md"
            first.write_text('{"status":"old"}', encoding="utf-8")
            second.write_text("old report", encoding="utf-8")

            research.atomic_write_texts([
                (second, "new report"),
                (first, '{"status":"complete"}'),
            ])

            self.assertEqual(first.read_text(encoding="utf-8"), '{"status":"complete"}')
            self.assertEqual(second.read_text(encoding="utf-8"), "new report")

    def test_atomic_write_preserves_existing_files_if_staging_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "research.json"
            second = Path(directory) / "reports.md"
            first.write_text('{"status":"last-known-good"}', encoding="utf-8")
            second.write_text("last good report", encoding="utf-8")
            original_mkstemp = research.tempfile.mkstemp
            calls = 0

            def fail_second_stage(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated disk error")
                return original_mkstemp(*args, **kwargs)

            with patch("research.tempfile.mkstemp", side_effect=fail_second_stage):
                with self.assertRaisesRegex(OSError, "simulated disk error"):
                    research.atomic_write_texts([
                        (second, "new report"),
                        (first, '{"status":"complete"}'),
                    ])

            self.assertEqual(first.read_text(encoding="utf-8"), '{"status":"last-known-good"}')
            self.assertEqual(second.read_text(encoding="utf-8"), "last good report")
            self.assertEqual(list(Path(directory).glob(".*.tmp")), [])

    def test_invalid_history_fails_closed_instead_of_being_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            history_file = Path(directory) / "history.json"
            history_file.write_text("{not valid json", encoding="utf-8")
            with patch.object(research, "HISTORY", history_file):
                with self.assertRaisesRegex(RuntimeError, "unreadable"):
                    research.load_history()
            self.assertEqual(history_file.read_text(encoding="utf-8"), "{not valid json")


if __name__ == "__main__":
    unittest.main()
