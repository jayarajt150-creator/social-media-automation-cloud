"""Durable, per-platform publishing state with duplicate protection.

This module does not publish content. It records claims and outcomes so a later
publisher can safely coordinate LinkedIn and Instagram independently.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LEDGER_PATH = ROOT / "data" / "publishing" / "publishing_ledger.json"
PLATFORMS = ("linkedin", "instagram")
BLOCKING_STATUSES = {"in_progress", "submitted", "succeeded", "unknown"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_fingerprint(package: dict[str, Any], platform: str | None = None) -> str:
    """Hash one platform's copy, excluding run timestamps and volatile Cloudinary URLs."""
    linkedin = package.get("linkedin")
    instagram = package.get("instagram")
    if not isinstance(linkedin, dict) or not isinstance(instagram, dict):
        raise ValueError("Content package must include LinkedIn and Instagram objects.")
    if platform not in (None, *PLATFORMS):
        raise ValueError(f"Unsupported platform: {platform}")

    # Cloudinary URLs contain per-run identifiers. Excluding them ensures that
    # re-uploading identical slide content cannot bypass duplicate protection.
    linkedin_payload = {
        "hook": linkedin.get("hook"),
        "body": linkedin.get("body"),
        "cta": linkedin.get("cta"),
        "hashtags": linkedin.get("hashtags"),
    }
    instagram_payload = {
        "caption": instagram.get("caption"),
        "hashtags": instagram.get("hashtags"),
        "slides": instagram.get("slides"),
    }
    if platform == "linkedin":
        payload = {"platform": "linkedin", "content": linkedin_payload}
    elif platform == "instagram":
        payload = {"platform": "instagram", "content": instagram_payload}
    else:
        payload = {"linkedin": linkedin_payload, "instagram": instagram_payload}
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def empty_ledger() -> dict[str, Any]:
    return {"version": 1, "updated_at": utc_now(), "items": {}}


def load_ledger(path: Path = LEDGER_PATH) -> dict[str, Any]:
    if not path.exists():
        return empty_ledger()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Publishing ledger is unreadable; refusing to publish.") from exc
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("items"), dict):
        raise ValueError("Publishing ledger has an unsupported or invalid structure.")
    return data


def save_ledger(ledger: dict[str, Any], path: Path = LEDGER_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ledger["updated_at"] = utc_now()
    content = json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def get_or_create_item(
    ledger: dict[str, Any], package: dict[str, Any], platform: str | None = None
) -> tuple[str, dict[str, Any]]:
    fingerprint = content_fingerprint(package, platform)
    items = ledger.setdefault("items", {})
    source_topic = package.get("source_topic")
    source_title = source_topic.get("title", "") if isinstance(source_topic, dict) else ""
    target_platforms = (platform,) if platform in PLATFORMS else PLATFORMS
    item = items.setdefault(fingerprint, {
        "content_fingerprint": fingerprint,
        "source_topic": str(source_title),
        "platform": platform,
        "generated_at": package.get("generated_at"),
        "platforms": {
            plat: {"status": "pending", "attempts": 0}
            for plat in target_platforms
        },
    })
    if not isinstance(item.get("platforms"), dict):
        raise ValueError("Ledger entry has invalid platform state.")
    for plat in target_platforms:
        item["platforms"].setdefault(plat, {"status": "pending", "attempts": 0})
    return fingerprint, item


def claim_platform(ledger: dict[str, Any], package: dict[str, Any], platform: str) -> str:
    """Claim one platform; uncertain or successful prior attempts are never retried."""
    if platform not in PLATFORMS:
        raise ValueError(f"Unsupported platform: {platform}")
    fingerprint, item = get_or_create_item(ledger, package, platform)
    state = item["platforms"][platform]
    status = state.get("status", "pending")
    if status in BLOCKING_STATUSES:
        raise RuntimeError(f"Refusing duplicate {platform} attempt: current status is {status}.")
    if status not in {"pending", "failed"}:
        raise ValueError(f"Invalid {platform} status: {status}")
    state.update({
        "status": "in_progress",
        "attempts": int(state.get("attempts", 0)) + 1,
        "started_at": utc_now(),
        "updated_at": utc_now(),
        "error": None,
    })
    return fingerprint


def record_outcome(
    ledger: dict[str, Any],
    fingerprint: str,
    platform: str,
    status: str,
    *,
    external_id: str | None = None,
    permalink: str | None = None,
    error: str | None = None,
) -> None:
    if platform not in PLATFORMS:
        raise ValueError(f"Unsupported platform: {platform}")
    if status not in {"submitted", "succeeded", "failed", "unknown"}:
        raise ValueError("Outcome must be submitted, succeeded, failed, or unknown.")
    item = ledger.get("items", {}).get(fingerprint)
    if not isinstance(item, dict):
        raise KeyError("Publishing ledger entry does not exist.")
    state = item.get("platforms", {}).get(platform)
    if not isinstance(state, dict) or state.get("status") != "in_progress":
        raise RuntimeError(f"Cannot record {platform} outcome without an active claim.")
    state.update({
        "status": status,
        "finished_at": utc_now(),
        "updated_at": utc_now(),
        "external_id": external_id,
        "permalink": permalink,
        "error": (error or "")[:1000] or None,
    })


def publish_readiness(ledger: dict[str, Any], package: dict[str, Any]) -> dict[str, str]:
    readiness = {}
    for platform in PLATFORMS:
        fingerprint = content_fingerprint(package, platform)
        item = ledger.get("items", {}).get(fingerprint)
        readiness[platform] = (
            item.get("platforms", {}).get(platform, {}).get("status", "pending")
            if isinstance(item, dict)
            else "pending"
        )
    return readiness
