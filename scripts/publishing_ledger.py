"""Durable, per-platform publishing state with duplicate protection and CLI resolution.

This module does not publish content. It records claims and outcomes so a later
publisher can safely coordinate LinkedIn and Instagram independently.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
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
    source_pillar = source_topic.get("content_pillar", "") if isinstance(source_topic, dict) else ""
    raw_urls = source_topic.get("source_urls", []) if isinstance(source_topic, dict) else []
    source_urls = [u for u in raw_urls if isinstance(u, str) and u.startswith("https://")] if isinstance(raw_urls, list) else []
    target_platforms = (platform,) if platform in PLATFORMS else PLATFORMS
    entry_template: dict[str, Any] = {
        "content_fingerprint": fingerprint,
        "source_topic": str(source_title),
        "platform": platform,
        "generated_at": package.get("generated_at"),
        "platforms": {
            plat: {"status": "pending", "attempts": 0}
            for plat in target_platforms
        },
    }
    if source_pillar:
        entry_template["content_pillar"] = str(source_pillar)
    if source_urls:
        entry_template["source_urls"] = source_urls

    item = items.setdefault(fingerprint, entry_template)
    if not isinstance(item.get("platforms"), dict):
        raise ValueError("Ledger entry has invalid platform state.")
    if source_pillar and not item.get("content_pillar"):
        item["content_pillar"] = str(source_pillar)
    if source_urls and not item.get("source_urls"):
        item["source_urls"] = source_urls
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


def resolve_entry(
    ledger: dict[str, Any],
    fingerprint: str,
    platform: str,
    status: str,
    *,
    external_id: str | None = None,
    permalink: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Manually resolve an unknown, in_progress, submitted, or failed entry via CLI."""
    if platform not in PLATFORMS:
        raise ValueError(f"Unsupported platform: {platform}")
    if status not in {"failed", "succeeded"}:
        raise ValueError("Resolution status must be 'failed' or 'succeeded'.")
    items = ledger.get("items", {})
    matches = [fp for fp in items if fp == fingerprint or fp.startswith(fingerprint)]
    if not matches:
        raise KeyError(f"No ledger entry found matching fingerprint '{fingerprint}'.")
    if len(matches) > 1:
        raise ValueError(f"Ambiguous fingerprint prefix '{fingerprint}' matched {len(matches)} entries.")
    full_fp = matches[0]
    item = items[full_fp]
    state = item.get("platforms", {}).get(platform)
    if not isinstance(state, dict):
        raise KeyError(f"Platform '{platform}' not found on entry {full_fp}.")
    current = state.get("status", "pending")
    if current not in {"unknown", "in_progress", "submitted", "failed"}:
        raise RuntimeError(f"Cannot resolve {platform} entry from status '{current}'.")
    state["status"] = status
    state["updated_at"] = utc_now()
    if external_id is not None:
        state["external_id"] = external_id.strip() or None
    if permalink is not None:
        state["permalink"] = permalink.strip() or None
    if note:
        state["verification"] = note.strip()
    elif status == "succeeded":
        state["verification"] = "operator_verified_live"
    else:
        state["verification"] = "operator_confirmed_not_published"
    return state


def list_unresolved(ledger: dict[str, Any]) -> list[dict[str, Any]]:
    """Return all ledger platform attempts currently in unknown or in_progress state."""
    unresolved: list[dict[str, Any]] = []
    items = ledger.get("items", {}) if isinstance(ledger, dict) else {}
    for fp, item in items.items():
        if not isinstance(item, dict):
            continue
        platforms = item.get("platforms", {})
        if not isinstance(platforms, dict):
            continue
        for plat, state in platforms.items():
            if not isinstance(state, dict):
                continue
            status = state.get("status")
            if status in {"unknown", "in_progress"}:
                unresolved.append({
                    "fingerprint": fp,
                    "platform": plat,
                    "status": status,
                    "topic": item.get("source_topic", ""),
                    "updated_at": state.get("updated_at") or state.get("started_at") or item.get("generated_at"),
                    "error": state.get("error"),
                })
    return unresolved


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect or manually resolve publishing ledger entries.")
    parser.add_argument("--ledger", type=Path, default=LEDGER_PATH, help="Path to publishing_ledger.json")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list-unresolved", action="store_true", help="List unknown/in_progress attempts")
    group.add_argument("--resolve", metavar="FINGERPRINT", help="Fingerprint (or unique prefix) to resolve")
    parser.add_argument("--platform", choices=PLATFORMS, help="Platform to resolve (required with --resolve)")
    parser.add_argument("--status", choices=("failed", "succeeded"), help="Target status (required with --resolve)")
    parser.add_argument("--external-id", default=None, help="Optional confirmed provider post ID")
    parser.add_argument("--permalink", default=None, help="Optional confirmed post URL")
    parser.add_argument("--note", default=None, help="Optional operator verification note")
    args = parser.parse_args(argv)

    ledger = load_ledger(args.ledger)
    if args.list_unresolved:
        unresolved = list_unresolved(ledger)
        if not unresolved:
            print("No unresolved (unknown or in_progress) entries found.")
            return 0
        for row in unresolved:
            err = f" | error={str(row['error'])[:120]}" if row.get("error") else ""
            print(
                f"{row['fingerprint'][:12]} | {row['platform']} | {row['status']} | "
                f"{row['updated_at']} | {row['topic']}{err}"
            )
        return 0

    if not args.platform or not args.status:
        parser.error("--resolve requires --platform and --status.")
    resolved = resolve_entry(
        ledger,
        args.resolve,
        args.platform,
        args.status,
        external_id=args.external_id,
        permalink=args.permalink,
        note=args.note,
    )
    save_ledger(ledger, args.ledger)
    print(f"Resolved {args.resolve} ({args.platform}) -> {resolved['status']} ({resolved.get('verification', '')}).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"Ledger command failed: {type(exc).__name__}: {exc}")
        sys.exit(1)
