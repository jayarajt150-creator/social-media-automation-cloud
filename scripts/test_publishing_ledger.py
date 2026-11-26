"""Offline tests for publishing ledger idempotency and outcome handling."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publishing_ledger import (
    claim_platform, content_fingerprint, empty_ledger, load_ledger,
    publish_readiness, record_outcome, save_ledger,
)


def sample_package():
    return {
        "generated_at": "2026-11-26T12:00:00+00:00",
        "source_topic": {"title": "Example topic"},
        "linkedin": {"hook": "A useful hook", "body": "Specific insight", "cta": "Discuss", "hashtags": ["#Marketing"]},
        "instagram": {
            "caption": "A concise caption",
            "hashtags": ["#Marketing"],
            "slides": [{"headline": f"Slide {n}", "body": f"Body {n}"} for n in range(1, 7)],
            "cloudinary_assets": [{"slide": n, "secure_url": f"https://res.cloudinary.com/demo/{n}.png"} for n in range(1, 7)],
        },
    }


class PublishingLedgerTests(unittest.TestCase):
    def test_fingerprint_is_stable(self):
        package = sample_package()
        self.assertEqual(content_fingerprint(package), content_fingerprint(package))

    def test_regenerated_cloudinary_urls_do_not_change_content_fingerprint(self):
        package = sample_package()
        regenerated = copy.deepcopy(package)
        regenerated["generated_at"] = "2026-11-27T12:00:00+00:00"
        regenerated["instagram"]["cloudinary_assets"] = [
            {"slide": i, "secure_url": f"https://res.cloudinary.com/demo/new-run/{i}.png"}
            for i in range(1, 7)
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

    def test_linkedin_duplicate_blocks_even_when_instagram_changes(self):
        ledger = empty_ledger()
        package = sample_package()
        fingerprint = claim_platform(ledger, package, "linkedin")
        record_outcome(ledger, fingerprint, "linkedin", "submitted")
        changed_package = copy.deepcopy(package)
        changed_package["instagram"]["caption"] = "A new Instagram caption"
        with self.assertRaisesRegex(RuntimeError, "current status is submitted"):
            claim_platform(ledger, changed_package, "linkedin")
        # Instagram content is independent and can still be submitted once.
        claim_platform(ledger, changed_package, "instagram")

    def test_claim_blocks_duplicate_in_progress_and_success(self):
        ledger = empty_ledger()
        package = sample_package()
        fingerprint = claim_platform(ledger, package, "linkedin")
        with self.assertRaises(RuntimeError):
            claim_platform(ledger, package, "linkedin")
        record_outcome(ledger, fingerprint, "linkedin", "succeeded", external_id="post-123")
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
