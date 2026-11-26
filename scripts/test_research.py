"""Offline tests for daily research validation and safe cache replacement."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import research


class ResearchPipelineTests(unittest.TestCase):
    def test_validate_topics_accepts_nonempty_valid_topics(self):
        topics = research.validate_topics({
            "topics": [
                {"title": "Topic A"},
                {"title": "Topic B"},
                {"title": "Topic C"},
                {"title": "Topic D"},
            ]
        })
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
                    research.validate_topics(response)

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
