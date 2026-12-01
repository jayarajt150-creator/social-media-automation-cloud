"""Offline tests for publishing ledger idempotency and outcome handling."""
from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from publishing_ledger import (
    LEDGER_PATH,
    claim_platform,
    content_fingerprint,
    empty_ledger,
    load_ledger,
    publish_readiness,
    record_outcome,
    save_ledger,
)


def sample_package():
    return {
        "generated_at": "2026-11-26T12:00:00+00:00",
        "source_topic": {"title": "Example topic"},
        "linkedin": {"hook": "A useful hook", "body": "Specific insight", "cta": "Discuss", "hashtags": ["#Marketing"]},
        "instagram": {
            "caption": "A concise caption",
            "hashtags": ["#Marketing"],
            "slides": [{"headline": f"Slide {n}", "body": f"Body {n}"} for n in range(1, 5)],
            "cloudinary_assets": [{"slide": n, "secure_url": f"https://res.cloudinary.com/demo/{n}.png"} for n in range(1, 5)],
        },
    }


class PublishingLedgerTests(unittest.TestCase):
    def test_verified_first_live_posts_are_seeded(self):
        ledger = load_ledger(LEDGER_PATH)
        linkedin_hash = "24bb134787105b92fec818f8b0f3e897020923336a1aef2200254833938c2cdf"
        instagram_hash = "273878bd0b0288955f4f2b5e8b27352d5459e3364c05f10ee8469bb4a0f2f94e"
        self.assertEqual(
            ledger["items"][linkedin_hash]["platforms"]["linkedin"]["status"],
            "succeeded",
        )
        self.assertEqual(
            ledger["items"][instagram_hash]["platforms"]["instagram"]["status"],
            "succeeded",
        )

    def test_fingerprint_is_stable(self):
        package = sample_package()
        self.assertEqual(content_fingerprint(package), content_fingerprint(package))

    def test_regenerated_cloudinary_urls_do_not_change_content_fingerprint(self):
        package = sample_package()
        regenerated = copy.deepcopy(package)
        regenerated["generated_at"] = "2026-11-27T12:00:00+00:00"
        regenerated["instagram"]["cloudinary_assets"] = [
            {"slide": i, "secure_url": f"https://res.cloudinary.com/demo/new-run/{i}.png"}
            for i in range(1, 5)
        ]
        self.assertEqual(content_fingerprint(package), content_fingerprint(regenerated))

    def test_platform_fingerprints_are_independent(self):
        package = sample_package()
        changed_instagram = copy.deepcopy(package)
        changed_instagram["instagram"]["caption"] = "A different caption"
        self.assertEqual(
            content_fingerprint(package, "linkedin"),
            content_fingerprint(changed_instagram, "linkedin"),
        )
        self.assertNotEqual(
            content_fingerprint(package, "instagram"),
            content_fingerprint(changed_instagram, "instagram"),
        )

    def test_per_platform_claim_only_stores_claimed_platform_key(self):
        ledger = empty_ledger()
        package = sample_package()
        fp = claim_platform(ledger, package, "linkedin")
        self.assertEqual(list(ledger["items"][fp]["platforms"].keys()), ["linkedin"])

    def test_linkedin_duplicate_blocks_even_when_instagram_changes(self):
        ledger = empty_ledger()
        package = sample_package()
        fingerprint = claim_platform(ledger, package, "linkedin")
        record_outcome(ledger, fingerprint, "linkedin", "submitted")
        changed_package = copy.deepcopy(package)
        changed_package["instagram"]["caption"] = "A new Instagram caption"
        with self.assertRaisesRegex(RuntimeError, "current status is submitted"):
            claim_platform(ledger, changed_package, "linkedin")
        claim_platform(ledger, changed_package, "instagram")

    def test_claim_blocks_duplicate_in_progress_and_success(self):
        ledger = empty_ledger()
        package = sample_package()
        fingerprint = claim_platform(ledger, package, "linkedin")
        with self.assertRaises(RuntimeError):
            claim_platform(ledger, package, "linkedin")
        record_outcome(
            ledger, fingerprint, "linkedin", "succeeded",
            external_id="post-123",
            permalink="https://www.linkedin.com/feed/update/post-123/",
        )
        saved_state = ledger["items"][fingerprint]["platforms"]["linkedin"]
        self.assertEqual(saved_state["external_id"], "post-123")
        self.assertEqual(saved_state["permalink"], "https://www.linkedin.com/feed/update/post-123/")
        with self.assertRaises(RuntimeError):
            claim_platform(ledger, package, "linkedin")

    def test_submitted_outcome_blocks_retry(self):
        ledger = empty_ledger()
        package = sample_package()
        fingerprint = claim_platform(ledger, package, "instagram")
        record_outcome(ledger, fingerprint, "instagram", "submitted")
        self.assertEqual(publish_readiness(ledger, package)["instagram"], "submitted")
        with self.assertRaisesRegex(RuntimeError, "current status is submitted"):
            claim_platform(ledger, package, "instagram")

    def test_platforms_are_independent(self):
        ledger = empty_ledger()
        package = sample_package()
        fingerprint = claim_platform(ledger, package, "linkedin")
        record_outcome(ledger, fingerprint, "linkedin", "succeeded")
        claim_platform(ledger, package, "instagram")
        self.assertEqual(publish_readiness(ledger, package), {
            "linkedin": "succeeded", "instagram": "in_progress"
        })

    def test_unknown_outcome_cannot_be_retried(self):
        ledger = empty_ledger()
        package = sample_package()
        fingerprint = claim_platform(ledger, package, "instagram")
        record_outcome(ledger, fingerprint, "instagram", "unknown", error="Timed out after request.")
        with self.assertRaises(RuntimeError):
            claim_platform(ledger, package, "instagram")

    def test_definite_failure_can_be_retried(self):
        ledger = empty_ledger()
        package = sample_package()
        fingerprint = claim_platform(ledger, package, "linkedin")
        record_outcome(ledger, fingerprint, "linkedin", "failed", error="Rejected before creation.")
        claim_platform(ledger, package, "linkedin")
        self.assertEqual(ledger["items"][fingerprint]["platforms"]["linkedin"]["attempts"], 2)

    def test_ledger_persists_atomically(self):
        ledger = empty_ledger()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.json"
            save_ledger(ledger, path)
            self.assertEqual(load_ledger(path)["version"], 1)

    def test_payload_change_changes_fingerprint(self):
        package = sample_package()
        original = content_fingerprint(package)
        package["linkedin"]["body"] = "Changed copy"
        self.assertNotEqual(original, content_fingerprint(package))


if __name__ == "__main__":
    unittest.main()
