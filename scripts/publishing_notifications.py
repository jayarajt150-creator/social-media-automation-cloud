"""Webhook alerts and daily summaries for LinkedIn/Instagram publishing."""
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
RESEARCH_CACHE_PATH = ROOT / "data" / "research.json"
RESEARCH_MAX_AGE_HOURS = 24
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

    # Zapier can wrap a provider response alongside request metadata. Prefer
    # provider result containers so a request ID cannot be mistaken for a post ID.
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
    # Prefer explicitly typed provider post IDs before generic object IDs.
    for node in nodes:
        for key, value in node.items():
            if str(key).lower() in explicit_id_keys and isinstance(value, (str, int)):
                candidate_id = str(value).strip()
                if candidate_id and len(candidate_id) <= 255:
                    external_id = candidate_id
                    break
        if external_id:
            break

    # Generic "id" is accepted only from the provider result/data section.
    if external_id is None:
        for node in nodes:
            value = node.get("id")
            if isinstance(value, (str, int)):
                candidate_id = str(value).strip()
                if candidate_id and len(candidate_id) <= 255:
                    external_id = candidate_id
                    break

    permalink = None
    # Prefer explicitly named permalink fields over generic URLs.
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
    for node in nodes:
        for key, value in node.items():
            normalized_key = str(key).lower()
            if normalized_key in {"error", "errors"} and value not in (None, "", [], {}):
                provider_error = True
            if normalized_key == "success" and value is False:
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


def load_research_status(
    cache_path: Path = RESEARCH_CACHE_PATH,
    *,
    now: datetime | None = None,
    max_age_hours: int = RESEARCH_MAX_AGE_HOURS,
) -> dict[str, Any]:
    """Inspect data/research.json and report whether daily research is fresh or stale/missed."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    if not cache_path.exists():
        return {
            "ok": False,
            "status": "missing",
            "generated_at": None,
            "age_hours": None,
            "topic_count": 0,
            "detail": "Research cache file is missing.",
        }

    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        return {
            "ok": False,
            "status": "invalid",
            "generated_at": None,
            "age_hours": None,
            "topic_count": 0,
            "detail": f"Research cache is unreadable ({type(exc).__name__}).",
        }

    if not isinstance(cache, dict):
        return {
            "ok": False,
            "status": "invalid",
            "generated_at": None,
            "age_hours": None,
            "topic_count": 0,
            "detail": "Research cache is not a JSON object.",
        }

    generated_at_raw = cache.get("generated_at")
    topics = cache.get("topics")
    topic_count = len(topics) if isinstance(topics, list) else 0
    if not isinstance(generated_at_raw, str) or not generated_at_raw.strip():
        return {
            "ok": False,
            "status": "invalid",
            "generated_at": None,
            "age_hours": None,
            "topic_count": topic_count,
            "detail": "Research cache is missing generated_at.",
        }

    try:
        generated_at = datetime.fromisoformat(generated_at_raw.strip().replace("Z", "+00:00"))
    except (TypeError, ValueError, OverflowError):
        return {
            "ok": False,
            "status": "invalid",
            "generated_at": generated_at_raw,
            "age_hours": None,
            "topic_count": topic_count,
            "detail": f"Research cache has invalid generated_at: {generated_at_raw}",
        }

    if generated_at.tzinfo is None:
        return {
            "ok": False,
            "status": "invalid",
            "generated_at": generated_at_raw,
            "age_hours": None,
            "topic_count": topic_count,
            "detail": "Research cache generated_at is missing a timezone.",
        }

    age_seconds = (now.astimezone(timezone.utc) - generated_at.astimezone(timezone.utc)).total_seconds()
    age_hours = round(age_seconds / 3600.0, 1)
    if cache.get("status") != "complete" or topic_count == 0:
        return {
            "ok": False,
            "status": "invalid",
            "generated_at": generated_at_raw,
            "age_hours": age_hours,
            "topic_count": topic_count,
            "detail": f"Research cache status={cache.get('status')!r}, topics={topic_count}.",
        }

    if age_seconds > max_age_hours * 3600:
        return {
            "ok": False,
            "status": "stale",
            "generated_at": generated_at_raw,
            "age_hours": age_hours,
            "topic_count": topic_count,
            "detail": f"Last updated {generated_at_raw} ({age_hours}h ago; exceeds {max_age_hours}h limit).",
        }

    return {
        "ok": True,
        "status": "ok",
        "generated_at": generated_at_raw,
        "age_hours": age_hours,
        "topic_count": topic_count,
        "detail": f"Last updated {generated_at_raw} ({topic_count} topics).",
    }


def format_research_alert(
    *,
    heading: str,
    status: str,
    research_status: dict[str, Any],
    error_detail: str | None = None,
    now: datetime | None = None,
    run_url: str | None = None,
) -> str:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    lines = [
        f"{heading} — {now.astimezone(timezone.utc).strftime('%d %b %Y %H:%M UTC')}",
        "",
        f"Status: {status.upper()}",
        f"Research cache: {str(research_status.get('status', 'unknown')).upper()} — {research_status.get('detail', '')}",
    ]
    if error_detail:
        clean_error = " ".join(str(error_detail).split())
        lines.append(f"Error: {clean_error[:500]}")
    if run_url:
        lines.extend(["", f"Workflow run: {run_url}"])
    return "\n".join(lines)


def format_status_summary(
    ledger: dict[str, Any],
    *,
    heading: str = "Daily publishing summary",
    now: datetime | None = None,
    run_url: str | None = None,
    research_status: dict[str, Any] | None = None,
) -> str:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    lines = [
        f"{heading} — {now.astimezone(timezone.utc).strftime('%d %b %Y %H:%M UTC')}",
        "",
    ]
    if research_status is not None:
        if research_status.get("ok"):
            lines.append(f"Daily research: OK — {research_status.get('detail', '')}")
        else:
            state = "STALE/MISSED" if research_status.get("status") == "stale" else str(
                research_status.get("status", "invalid")
            ).upper()
            lines.append(f"Daily research: {state} — {research_status.get('detail', '')}")
        lines.append("")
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
    if run_url:
        lines.extend(["", f"Workflow run: {run_url}"])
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
        # Zapier Catch Hooks and other generic JSON webhook receivers.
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
        headers={"Content-Type": "application/json", "User-Agent": "social-media-automation-cloud/1.0"},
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


def _read_error_detail() -> str | None:
    error_file = os.environ.get("RESEARCH_ERROR_FILE", "").strip()
    if error_file:
        try:
            content = Path(error_file).read_text(encoding="utf-8").strip()
            if content:
                return content
        except OSError:
            pass
    env_error = os.environ.get("RESEARCH_ERROR", "").strip()
    return env_error or None


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--daily-summary", action="store_true")
    group.add_argument("--failure-alert", action="store_true")
    group.add_argument("--run-summary", action="store_true")
    group.add_argument("--research-failure-alert", action="store_true")
    group.add_argument("--research-run-summary", action="store_true")
    args = parser.parse_args()

    try:
        run_url = os.environ.get("GITHUB_RUN_URL")
        if args.research_failure_alert or args.research_run_summary:
            research_status = load_research_status(RESEARCH_CACHE_PATH)
            if args.research_failure_alert:
                outcome = os.environ.get("RESEARCH_OUTCOME", "failed")
                error_detail = _read_error_detail()
                if not error_detail and outcome == "save_failed":
                    error_detail = "Failed to commit or push updated daily research files."
                message = format_research_alert(
                    heading="Daily research workflow failure",
                    status=outcome,
                    research_status=research_status,
                    error_detail=error_detail,
                    run_url=run_url,
                )
                write_github_step_summary("## " + message.replace("\n", "\n\n"))
                print(message)
                send_webhook(message, event="research_failure")
                return 0

            outcome = os.environ.get("RESEARCH_OUTCOME", "succeeded")
            message = format_research_alert(
                heading="Daily research run status",
                status=outcome,
                research_status=research_status,
                run_url=run_url,
            )
            write_github_step_summary("## " + message.replace("\n", "\n\n"))
            print(message)
            return 0

        from publishing_ledger import load_ledger, LEDGER_PATH

        ledger = load_ledger(LEDGER_PATH)
        research_status = load_research_status(RESEARCH_CACHE_PATH) if args.daily_summary else None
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
            research_status=research_status,
        )
        write_github_step_summary("## " + message.replace("\n", "\n\n"))
        print(message)
        # Run summaries appear in the workflow UI only. External messages are
        # reserved for daily digests and actual failures to avoid duplicate alerts.
        if args.run_summary:
            return 0
        send_webhook(message, event=event)
        return 0
    except Exception as exc:
        print(f"ERROR: Could not create/send publishing notification ({type(exc).__name__}): {str(exc)[:300]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
