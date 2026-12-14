"""Webhook alerts, approval previews, post verification, and daily summaries."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LEDGER_PATH = ROOT / "data" / "publishing" / "publishing_ledger.json"
PACKAGE_PATH = ROOT / "data" / "publishing" / "latest_content.json"
PLATFORMS = ("linkedin", "instagram")


def _json_documents(response_text: str) -> list[Any]:
    """Parse direct JSON responses and JSON embedded in surrounding text."""
    if not isinstance(response_text, str) or not response_text.strip():
        return []
    text = response_text.strip()
    try:
        return [json.loads(text)]
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    documents: list[Any] = []
    for index, character in enumerate(text):
        if character not in "{[":
            continue
        try:
            value, _end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            continue
        documents.append(value)
    return documents


def _walk(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def extract_publication_metadata(response_text: str, platform: str) -> dict[str, Any]:
    """Extract only provider-issued IDs and platform-owned permalinks from a response."""
    if platform not in PLATFORMS:
        raise ValueError(f"Unsupported platform: {platform}")

    documents = _json_documents(response_text)
    all_nodes = [node for document in documents for node in _walk(document)]

    result_nodes: list[dict[str, Any]] = []
    for document in documents:
        for node in _walk(document):
            for key, value in node.items():
                if str(key).lower() in {"results", "result", "data", "post", "media"}:
                    result_nodes.extend(_walk(value))
    nodes = result_nodes or all_nodes

    explicit_id_keys = {"post_id", "media_id", "share_id", "external_id", "urn"}
    accepted_host = "linkedin.com" if platform == "linkedin" else "instagram.com"

    def valid_permalink(value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        try:
            parsed = urllib.parse.urlsplit(value)
            host = (parsed.hostname or "").lower()
            if (
                parsed.scheme == "https"
                and (host == accepted_host or host.endswith("." + accepted_host))
                and parsed.username is None
                and parsed.password is None
            ):
                return value
        except ValueError:
            return None
        return None

    external_id = None
    for node in nodes:
        for key, value in node.items():
            if str(key).lower() in explicit_id_keys and isinstance(value, (str, int)):
                candidate_id = str(value).strip()
                if candidate_id and len(candidate_id) <= 255:
                    external_id = candidate_id
                    break
        if external_id:
            break

    if external_id is None:
        for node in nodes:
            value = node.get("id")
            if isinstance(value, (str, int)):
                candidate_id = str(value).strip()
                if candidate_id and len(candidate_id) <= 255:
                    external_id = candidate_id
                    break

    permalink = None
    for preferred_key in ("permalink", "post_url", "share_url", "link", "url"):
        for node in nodes:
            for key, value in node.items():
                if str(key).lower() == preferred_key:
                    permalink = valid_permalink(value)
                    if permalink:
                        break
            if permalink:
                break
        if permalink:
            break

    if external_id is None and platform == "linkedin" and permalink:
        match = re.search(r"(urn:li:(?:share|ugcPost):[A-Za-z0-9_-]+)", permalink)
        if match:
            external_id = match.group(1)

    provider_error = False
    for node in all_nodes:
        for key, value in node.items():
            normalized_key = str(key).lower()
            if normalized_key in {"error", "errors"} and value not in (None, "", [], {}):
                provider_error = True
            if normalized_key == "success" and value is False:
                provider_error = True
            if normalized_key == "iserror" and value is True:
                provider_error = True
            if normalized_key in {"status", "state"} and isinstance(value, str):
                if value.lower() in {"error", "failed", "failure"}:
                    provider_error = True

    return {
        "external_id": external_id,
        "permalink": permalink,
        "provider_error": provider_error,
        "json_parsed": bool(documents),
    }


def _parse_timestamp(value: Any) -> float:
    if not isinstance(value, str) or not value:
        return 0.0
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return 0.0


def latest_platform_statuses(ledger: dict[str, Any]) -> dict[str, dict[str, Any] | None]:
    """Return the newest non-pending ledger state for each publishing platform."""
    latest: dict[str, dict[str, Any] | None] = {platform: None for platform in PLATFORMS}
    latest_time = {platform: -1.0 for platform in PLATFORMS}

    items = ledger.get("items", {}) if isinstance(ledger, dict) else {}
    if not isinstance(items, dict):
        return latest

    for fingerprint, item in items.items():
        if not isinstance(item, dict):
            continue
        states = item.get("platforms", {})
        if not isinstance(states, dict):
            continue
        for platform in PLATFORMS:
            state = states.get(platform)
            if not isinstance(state, dict):
                continue
            status = state.get("status", "pending")
            if status == "pending":
                continue
            timestamp = (
                state.get("updated_at")
                or state.get("finished_at")
                or state.get("started_at")
                or item.get("generated_at")
            )
            numeric_timestamp = _parse_timestamp(timestamp)
            if numeric_timestamp >= latest_time[platform]:
                latest_time[platform] = numeric_timestamp
                latest[platform] = {
                    "platform": platform,
                    "fingerprint": fingerprint,
                    "status": status,
                    "source_topic": item.get("source_topic") or "Untitled content",
                    "generated_at": item.get("generated_at"),
                    "external_id": state.get("external_id"),
                    "permalink": state.get("permalink"),
                    "updated_at": timestamp,
                    "error": state.get("error"),
                }
    return latest


def count_unresolved_entries(ledger: dict[str, Any]) -> int:
    """Count platform attempts currently in unknown or in_progress states."""
    items = ledger.get("items", {}) if isinstance(ledger, dict) else {}
    if not isinstance(items, dict):
        return 0
    unresolved = 0
    for item in items.values():
        if not isinstance(item, dict):
            continue
        states = item.get("platforms", {})
        if not isinstance(states, dict):
            continue
        for platform in PLATFORMS:
            state = states.get(platform)
            if isinstance(state, dict) and state.get("status") in {"unknown", "in_progress"}:
                unresolved += 1
    return unresolved


def verify_submitted_posts(
    ledger: dict[str, Any],
    *,
    auto_promote: bool = False,
    timeout: int = 10,
) -> int:
    """Verify submitted entries with platform permalinks via lightweight HTTP checks."""
    items = ledger.get("items", {}) if isinstance(ledger, dict) else {}
    if not isinstance(items, dict):
        return 0
    verified_count = 0
    now_iso = datetime.now(timezone.utc).isoformat()

    for item in items.values():
        if not isinstance(item, dict):
            continue
        states = item.get("platforms", {})
        if not isinstance(states, dict):
            continue
        for platform in PLATFORMS:
            state = states.get(platform)
            if not isinstance(state, dict) or state.get("status") != "submitted":
                continue
            permalink = state.get("permalink")
            if not isinstance(permalink, str) or not permalink.startswith("https://"):
                continue
            req = urllib.request.Request(
                permalink,
                headers={"User-Agent": "social-media-automation-cloud/2.0"},
                method="HEAD",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    status_code = getattr(resp, "status", 200)
                if 200 <= status_code < 400:
                    state["verified_at"] = now_iso
                    state["verification"] = "http_permalink_reachable"
                    if auto_promote:
                        state["status"] = "succeeded"
                        state["updated_at"] = now_iso
                    verified_count += 1
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
                continue
    return verified_count


def format_status_summary(
    ledger: dict[str, Any],
    *,
    heading: str = "Daily publishing summary",
    now: datetime | None = None,
    run_url: str | None = None,
) -> str:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    lines = [
        f"{heading} — {now.astimezone(timezone.utc).strftime('%d %b %Y %H:%M UTC')}",
        "",
    ]
    statuses = latest_platform_statuses(ledger)
    for platform in PLATFORMS:
        entry = statuses[platform]
        label = "LinkedIn" if platform == "linkedin" else "Instagram"
        if not entry:
            lines.append(f"{label}: no publishing attempt recorded")
            continue
        topic = str(entry.get("source_topic") or "Untitled content").replace("\n", " ").strip()
        lines.append(f"{label}: {str(entry.get('status', 'unknown')).upper()} — {topic[:180]}")
        if entry.get("external_id"):
            lines.append(f"  Post ID: {entry['external_id']}")
        if entry.get("permalink"):
            lines.append(f"  Permalink: {entry['permalink']}")
        if entry.get("updated_at"):
            lines.append(f"  Last status update: {entry['updated_at']}")
        if entry.get("error"):
            lines.append(f"  Error: {str(entry['error'])[:300]}")

    unresolved = count_unresolved_entries(ledger)
    if unresolved:
        lines.extend([
            "",
            f"Attention: {unresolved} ledger attempt(s) are in UNKNOWN or IN_PROGRESS status and need manual verification.",
        ])

    if run_url:
        lines.extend(["", f"Workflow run: {run_url}"])
    return "\n".join(lines)


def format_approval_preview(
    package: dict[str, Any],
    *,
    run_url: str | None = None,
) -> str:
    """Format a compact preview message for human-in-the-loop approval before live publishing."""
    source_topic = package.get("source_topic") if isinstance(package.get("source_topic"), dict) else {}
    topic = str(source_topic.get("title") or "Untitled content").strip()
    pillar = str(source_topic.get("content_pillar") or "AI NEWS").strip()
    source_urls = source_topic.get("source_urls") if isinstance(source_topic.get("source_urls"), list) else []
    linkedin = package.get("linkedin") if isinstance(package.get("linkedin"), dict) else {}
    instagram = package.get("instagram") if isinstance(package.get("instagram"), dict) else {}

    slide1_url = None
    assets = instagram.get("cloudinary_assets")
    if isinstance(assets, list) and assets and isinstance(assets[0], dict):
        slide1_url = assets[0].get("secure_url")
    poster_url = (linkedin.get("cloudinary_asset") or {}).get("secure_url") if isinstance(linkedin.get("cloudinary_asset"), dict) else None

    lines = [
        f"Approval requested — [{pillar}] {topic[:180]}",
        "",
        f"LinkedIn hook: {str(linkedin.get('hook') or '').strip()[:220]}",
        f"LinkedIn body: {str(linkedin.get('body') or '').strip()[:360]}",
        f"Instagram caption: {str(instagram.get('caption') or '').strip()[:320]}",
    ]
    if source_urls:
        lines.append("Sources: " + ", ".join(str(u) for u in source_urls[:2]))
    if poster_url:
        lines.append(f"LinkedIn poster preview: {poster_url}")
    if slide1_url:
        lines.append(f"Carousel slide 1 preview: {slide1_url}")
    lines.extend([
        "",
        "To publish this approved package, trigger 'Generate and Publish Social Content' with approval_mode=approve_pending.",
    ])
    if run_url:
        lines.append(f"Workflow run: {run_url}")
    return "\n".join(lines)


def write_github_step_summary(markdown: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(markdown.rstrip() + "\n")


def send_webhook(
    message: str,
    *,
    event: str,
    webhook_url: str | None = None,
    timeout: int = 15,
) -> bool:
    """Send a generic JSON webhook compatible with common Slack/Discord/Zapier hooks."""
    target = (webhook_url or os.environ.get("PUBLISHING_ALERT_WEBHOOK_URL", "")).strip()
    if not target:
        print(
            "PUBLISHING_ALERT_WEBHOOK_URL is not configured; "
            "the status is available in the GitHub Actions job summary only."
        )
        return False

    parsed = urllib.parse.urlsplit(target)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Webhook URL must be an absolute HTTPS URL without embedded credentials.")

    host = (parsed.hostname or "").lower()
    if host.endswith("slack.com"):
        payload = {"text": message[:1800]}
    elif host in {"discord.com", "www.discord.com", "discordapp.com", "www.discordapp.com"}:
        payload = {"content": message[:1800]}
    else:
        payload = {
            "text": message[:1800],
            "content": message[:1800],
            "message": message[:1800],
            "event": event,
            "repository": os.environ.get("GITHUB_REPOSITORY", ""),
            "run_url": os.environ.get("GITHUB_RUN_URL", ""),
        }
    request = urllib.request.Request(
        target,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "social-media-automation-cloud/2.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            if status < 200 or status >= 300:
                raise RuntimeError(f"Webhook returned HTTP status {status}.")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Webhook returned HTTP status {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Webhook delivery failed ({type(exc).__name__}).") from exc
    print(f"Publishing notification delivered (HTTP {status}).")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--daily-summary", action="store_true")
    group.add_argument("--failure-alert", action="store_true")
    group.add_argument("--run-summary", action="store_true")
    group.add_argument("--send-approval-preview", action="store_true")
    parser.add_argument("--verify-submitted", action="store_true")
    parser.add_argument("--persist-verification", action="store_true")
    args = parser.parse_args(argv)

    try:
        run_url = os.environ.get("GITHUB_RUN_URL")
        if args.send_approval_preview:
            if not PACKAGE_PATH.is_file():
                raise FileNotFoundError("Generated content package is missing for approval preview.")
            package = json.loads(PACKAGE_PATH.read_text(encoding="utf-8"))
            message = format_approval_preview(package, run_url=run_url)
            write_github_step_summary("## " + message.replace("\n", "\n\n"))
            print(message)
            send_webhook(message, event="publishing_approval_requested")
            return 0

        from publishing_ledger import LEDGER_PATH as ledger_path, load_ledger, save_ledger

        ledger = load_ledger(ledger_path)
        if args.verify_submitted:
            auto_promote = os.environ.get("AUTO_PROMOTE_VERIFIED", "").strip().lower() in {"1", "true", "yes"}
            verified = verify_submitted_posts(ledger, auto_promote=auto_promote)
            if verified and args.persist_verification:
                save_ledger(ledger, ledger_path)
            print(f"Verified {verified} submitted permalink(s).")

        if args.failure_alert:
            heading = "Publishing workflow failure"
            event = "publishing_failure"
        elif args.run_summary:
            heading = "Publishing run status"
            event = "publishing_run_summary"
        else:
            heading = "Daily publishing summary"
            event = "publishing_daily_summary"

        message = format_status_summary(
            ledger,
            heading=heading,
            run_url=run_url,
        )
        write_github_step_summary("## " + message.replace("\n", "\n\n"))
        print(message)
        if args.run_summary:
            return 0
        send_webhook(message, event=event)
        return 0
    except Exception as exc:
        print(f"ERROR: Could not create/send publishing notification ({type(exc).__name__}): {str(exc)[:300]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
