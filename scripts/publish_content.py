"""Publish a generated LinkedIn native image post and Instagram carousel through Zapier MCP.

Publishing is opt-in and requires --publish plus ALLOW_SOCIAL_PUBLISHING=YES.
Every platform write is claimed and checkpointed in the repository ledger before the Zapier request.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from PIL import Image

from publishing_ledger import (
    LEDGER_PATH,
    claim_platform,
    load_ledger,
    publish_readiness,
    record_outcome,
    save_ledger,
)
from publishing_notifications import extract_publication_metadata

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_FILE = ROOT / "data" / "publishing" / "latest_content.json"
CONTENT_HISTORY_PATH = ROOT / "data" / "publishing" / "content_history.json"
ZAPIER_MCP_URL = "https://mcp.zapier.com/api/v1/connect"
INSTAGRAM_PAGE_ID_RE = re.compile(r"^\d{5,30}$")

LINKEDIN_NATIVE_IMAGE_ACTION = "code_action_linkedincliapi__publish_native_image_post"
LINKEDIN_NATIVE_IMAGE_TOOL = "linkedin_publish_native_image_post"
LINKEDIN_SHARE_ACTION = "share"
LINKEDIN_SHARE_TOOL = "linkedin_create_share_update"


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name, "").strip()
    return value if value else default


def load_package() -> dict[str, Any]:
    if not PACKAGE_FILE.is_file():
        raise FileNotFoundError("Generated content package is missing.")
    package = json.loads(PACKAGE_FILE.read_text(encoding="utf-8"))
    if not isinstance(package, dict):
        raise ValueError("Generated content package must be a JSON object.")
    if package.get("status") != "generated_not_published":
        raise ValueError("Content package is not in the expected generated state.")
    return package


def validate_instagram_page_id(page_id: str) -> str:
    cleaned = page_id.strip()
    if not cleaned:
        raise ValueError("INSTAGRAM_PAGE_ID is empty.")
    if not INSTAGRAM_PAGE_ID_RE.fullmatch(cleaned):
        raise ValueError(
            "INSTAGRAM_PAGE_ID must be a numeric Instagram Business Page ID (not a Zapier UUID). "
            "Run workflow_dispatch with inspect_instagram_page_options=true to find the numeric ID."
        )
    return cleaned


def require_publishing_config() -> dict[str, str]:
    required = {
        "LINKEDIN_CONNECTION_ID": _env("LINKEDIN_CONNECTION_ID"),
        "INSTAGRAM_CONNECTION_ID": _env("INSTAGRAM_CONNECTION_ID"),
        "INSTAGRAM_PAGE_ID": _env("INSTAGRAM_PAGE_ID"),
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise SystemExit(
            "Missing publishing connection config: " + ", ".join(missing)
        )
    try:
        validate_instagram_page_id(required["INSTAGRAM_PAGE_ID"])
    except ValueError as exc:
        raise SystemExit(f"Invalid publishing config: {exc}") from exc
    return required


def _first_source_url(package: dict[str, Any]) -> str | None:
    source_topic = package.get("source_topic")
    if not isinstance(source_topic, dict):
        return None
    urls = source_topic.get("source_urls")
    if not isinstance(urls, list):
        return None
    for url in urls:
        if isinstance(url, str) and url.startswith("https://"):
            return url
    return None


def _poster_cloudinary_url(package: dict[str, Any]) -> str | None:
    linkedin = package.get("linkedin")
    if not isinstance(linkedin, dict):
        return None
    poster_asset = linkedin.get("cloudinary_asset")
    if isinstance(poster_asset, dict):
        url = poster_asset.get("secure_url")
        if isinstance(url, str) and url.startswith("https://res.cloudinary.com/"):
            return url
    return None


def _poster_local_path(package: dict[str, Any]) -> Path | None:
    linkedin = package.get("linkedin")
    if not isinstance(linkedin, dict):
        return None
    poster_rel = linkedin.get("poster_path")
    if not isinstance(poster_rel, str) or not poster_rel.strip():
        return None
    candidate = (ROOT / poster_rel.replace("\\", "/")).resolve()
    try:
        candidate.relative_to(ROOT)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _encode_poster_jpeg_base64(path: Path) -> str:
    """Convert poster PNG to a compact high-quality JPEG base64 string for native upload."""
    with Image.open(path) as img:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=90, optimize=True)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def linkedin_action_spec(package: dict[str, Any]) -> tuple[str, str]:
    """Return (action_key, tool_name) for LinkedIn based on mode and poster availability."""
    post_mode = _env("LINKEDIN_POST_MODE", "native_image").lower()
    has_local_poster = _poster_local_path(package) is not None
    if post_mode == "native_image" and has_local_poster:
        return (
            _env("LINKEDIN_NATIVE_ACTION", LINKEDIN_NATIVE_IMAGE_ACTION),
            _env("LINKEDIN_NATIVE_TOOL", LINKEDIN_NATIVE_IMAGE_TOOL),
        )
    return (
        LINKEDIN_SHARE_ACTION,
        _env("LINKEDIN_TOOL", LINKEDIN_SHARE_TOOL),
    )


def build_linkedin_payload(package: dict[str, Any]) -> dict[str, Any]:
    linkedin = package.get("linkedin")
    if not isinstance(linkedin, dict):
        raise ValueError("LinkedIn content is missing.")
    parts = [
        str(linkedin.get("hook", "")).strip(),
        str(linkedin.get("body", "")).strip(),
        str(linkedin.get("cta", "")).strip(),
    ]
    hashtags = linkedin.get("hashtags", [])
    if isinstance(hashtags, list):
        parts.extend(str(tag).strip() for tag in hashtags if str(tag).strip())
    comment = "\n\n".join(part for part in parts if part)
    if not comment:
        raise ValueError("LinkedIn post text is empty.")
    if len(comment) > 3000:
        raise ValueError("LinkedIn post exceeds the 3,000-character safety limit.")

    post_mode = _env("LINKEDIN_POST_MODE", "native_image").lower()
    local_poster = _poster_local_path(package)
    poster_image_url = _poster_cloudinary_url(package)

    if post_mode == "text_only":
        return {"comment": comment, "visibility__code": "anyone"}

    if post_mode == "native_image" and local_poster is not None:
        # Native LinkedIn image post via Zapier custom code action: sends compact JPEG
        # base64 directly so Zapier uploads raw bytes to LinkedIn with zero external fetch.
        title = linkedin.get("hook") or package.get("source_topic", {}).get("title") or ""
        payload: dict[str, Any] = {
            "comment": comment,
            "image_base64": _encode_poster_jpeg_base64(local_poster),
            "content_type": "image/jpeg",
            "visibility": "PUBLIC",
        }
        if isinstance(title, str) and title.strip():
            payload["title"] = title.strip()[:200]
        return payload

    if post_mode == "image_card" and poster_image_url:
        payload = {
            "comment": comment,
            "visibility__code": "anyone",
            "content__submitted_image_url": poster_image_url,
            "content__submitted_url": _first_source_url(package) or poster_image_url,
        }
        title = linkedin.get("hook") or package.get("source_topic", {}).get("title")
        if isinstance(title, str) and title.strip():
            payload["content__title"] = title.strip()[:200]
        description = linkedin.get("body") or linkedin.get("hook")
        if isinstance(description, str) and description.strip():
            payload["content__description"] = description.strip()[:256]
        return payload

    return {"comment": comment, "visibility__code": "anyone"}


def build_instagram_payload(package: dict[str, Any]) -> dict[str, Any]:
    instagram = package.get("instagram")
    if not isinstance(instagram, dict):
        raise ValueError("Instagram content is missing.")
    if package.get("safety", {}).get("cloudinary_uploaded") is not True:
        raise ValueError("Instagram carousel images have not been uploaded to Cloudinary.")
    assets = instagram.get("cloudinary_assets")
    if not isinstance(assets, list) or len(assets) != 4:
        raise ValueError("Instagram publishing requires exactly four Cloudinary assets.")
    urls: list[str] = []
    for index, asset in enumerate(assets, start=1):
        if not isinstance(asset, dict) or asset.get("slide") != index:
            raise ValueError(f"Cloudinary asset order is invalid at slide {index}.")
        url = asset.get("secure_url")
        if not isinstance(url, str) or not url.startswith("https://res.cloudinary.com/"):
            raise ValueError(f"Cloudinary URL for slide {index} is missing or invalid.")
        urls.append(url)
    caption = str(instagram.get("caption", "")).strip()
    hashtags = instagram.get("hashtags", [])
    if isinstance(hashtags, list):
        caption_parts = [caption] + [str(tag).strip() for tag in hashtags if str(tag).strip()]
        caption = "\n\n".join(part for part in caption_parts if part)
    if not caption:
        raise ValueError("Instagram caption is empty.")
    if len(caption) > 2200:
        raise ValueError("Instagram caption exceeds 2,200 characters.")
    page_id = _env("INSTAGRAM_PAGE_ID")
    if page_id:
        validate_instagram_page_id(page_id)
    return {
        "media": urls,
        "caption": caption,
        "instagramPageId": page_id,
    }


def _tool_schema(tool: Any) -> dict[str, Any]:
    schema = getattr(tool, "inputSchema", None)
    if not isinstance(schema, dict):
        raise RuntimeError("Zapier write tool did not provide an input schema.")
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        raise RuntimeError("Zapier write tool schema has no properties object.")
    required = schema.get("required", [])
    if not isinstance(required, list):
        raise RuntimeError("Zapier write tool schema has an invalid required list.")
    if not {"selected_api", "action", "params"}.issubset(properties):
        raise RuntimeError(
            "Zapier write tool schema does not expose the required selected_api, action, "
            "and params fields. No publishing action was executed."
        )
    return schema


def make_write_arguments(
    schema: dict[str, Any],
    selected_api: str,
    action: str,
    tool_name: str,
    params: dict[str, Any],
    connection_id: str,
) -> dict[str, Any]:
    properties = schema["properties"]
    required = set(schema.get("required", []))
    arguments = {
        "selected_api": selected_api,
        "action": action,
        "tool_name": tool_name,
        "params": params,
        "connection_id": connection_id,
    }
    missing = required.difference(arguments)
    if missing:
        raise RuntimeError(
            "Zapier write tool has unsupported required fields: " + ", ".join(sorted(missing))
        )
    return {key: value for key, value in arguments.items() if key in properties}


def _result_text(result: Any) -> str:
    chunks: list[str] = []
    for item in getattr(result, "content", []) or []:
        if getattr(item, "type", None) == "text":
            chunks.append(str(getattr(item, "text", "")))
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        chunks.append(json.dumps(structured, ensure_ascii=False, default=str))
    return "\n".join(chunk for chunk in chunks if chunk).strip()[:6000]


def _redact_git_stderr(stderr: str) -> str:
    cleaned = re.sub(r"https://[^@\s]+@", "https://[REDACTED]@", stderr or "")
    cleaned = re.sub(r"(gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+)", "[REDACTED]", cleaned)
    return " ".join(cleaned.split())[:300]


def _run_git_command(arguments: list[str], *, allow_change: bool = False) -> int:
    """Run a quiet git command and avoid leaking credential-bearing stderr."""
    result = subprocess.run(
        arguments,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if result.returncode != 0 and not (allow_change and result.returncode == 1):
        command = arguments[1] if len(arguments) > 1 else arguments[0]
        detail = _redact_git_stderr(result.stderr)
        suffix = f" ({detail})" if detail else ""
        raise RuntimeError(
            f"Could not persist the publishing ledger: git {command} exited "
            f"with code {result.returncode}{suffix}. No new Zapier request should be sent."
        )
    return result.returncode


def persist_ledger_checkpoint(ledger: dict[str, Any]) -> None:
    """Save the ledger (and topic history if updated) and commit to main in GitHub Actions."""
    in_actions = _env("GITHUB_ACTIONS").lower() == "true"
    if in_actions and _env("GITHUB_REF") != "refs/heads/main":
        raise RuntimeError(
            "Real publishing is restricted to the main branch so duplicate-protection "
            "state is shared with future scheduled runs."
        )

    save_ledger(ledger, LEDGER_PATH)
    if not in_actions:
        return

    tracked_paths = [LEDGER_PATH.relative_to(ROOT).as_posix()]
    if CONTENT_HISTORY_PATH.exists():
        tracked_paths.append(CONTENT_HISTORY_PATH.relative_to(ROOT).as_posix())

    _run_git_command(["git", "config", "user.name", "github-actions[bot]"])
    _run_git_command([
        "git", "config", "user.email",
        "41898282+github-actions[bot]@users.noreply.github.com",
    ])
    _run_git_command(["git", "add", "--", *tracked_paths])
    changed = _run_git_command(
        ["git", "diff", "--cached", "--quiet", "--", *tracked_paths],
        allow_change=True,
    )
    if changed == 0:
        return

    _run_git_command([
        "git", "commit", "-m", "Record social publishing ledger checkpoint",
        "--", *tracked_paths,
    ])
    for attempt in range(1, 4):
        try:
            _run_git_command(["git", "push", "origin", "HEAD:refs/heads/main"])
            print("Publishing ledger checkpoint committed to main.")
            return
        except RuntimeError:
            if attempt == 3:
                raise
            _run_git_command(["git", "pull", "--rebase", "origin", "main"])


def claim_and_persist_platform(
    ledger: dict[str, Any],
    package: dict[str, Any],
    platform: str,
) -> str:
    """Persist an in-progress claim before the caller sends an external write."""
    fingerprint = claim_platform(ledger, package, platform)
    persist_ledger_checkpoint(ledger)
    return fingerprint


async def inspect_write_schema() -> int:
    token = _env("ZAPIER_MCP_TOKEN")
    if not token:
        print("ERROR: ZAPIER_MCP_TOKEN is not configured.")
        return 1
    async with streamablehttp_client(
        url=ZAPIER_MCP_URL,
        headers={"Authorization": f"Bearer {token}"},
    ) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            tool = tools.get("execute_zapier_write_action")
            if tool is None:
                print("ERROR: execute_zapier_write_action is unavailable.")
                return 1
            schema = _tool_schema(tool)
            print(json.dumps(schema, indent=2, ensure_ascii=False))
            print("Read-only schema inspection complete. No publishing action was executed.")
            return 0


async def publish_package(package: dict[str, Any]) -> int:
    config = require_publishing_config()
    token = _env("ZAPIER_MCP_TOKEN")
    if not token:
        print("ERROR: ZAPIER_MCP_TOKEN is not configured.")
        return 1

    linkedin_action, linkedin_tool = linkedin_action_spec(package)
    instagram_tool = _env("INSTAGRAM_TOOL", "instagram_for_business_publish_photo_s")

    linkedin_payload = build_linkedin_payload(package)
    instagram_payload = build_instagram_payload(package)
    ledger = load_ledger(LEDGER_PATH)
    package["publish_results"] = {
        "linkedin": {"status": "pending"},
        "instagram": {"status": "pending"},
    }
    PACKAGE_FILE.write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    try:
        async with streamablehttp_client(
            url=ZAPIER_MCP_URL,
            headers={"Authorization": f"Bearer {token}"},
        ) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                write_tool = tools.get("execute_zapier_write_action")
                if write_tool is None:
                    raise RuntimeError("Zapier execute_zapier_write_action tool is unavailable.")
                schema = _tool_schema(write_tool)

                submitted_platforms: list[str] = []
                blocked_platforms: list[str] = []
                failed_platforms: list[str] = []
                for platform, selected_api, action_key, tool_name, payload, connection_id in (
                    (
                        "linkedin",
                        "LinkedInCLIAPI",
                        linkedin_action,
                        linkedin_tool,
                        linkedin_payload,
                        config["LINKEDIN_CONNECTION_ID"],
                    ),
                    (
                        "instagram",
                        "InstagramBusinessCLIAPI",
                        "publish_media_v2",
                        instagram_tool,
                        instagram_payload,
                        config["INSTAGRAM_CONNECTION_ID"],
                    ),
                ):
                    try:
                        fingerprint = claim_and_persist_platform(ledger, package, platform)
                    except RuntimeError as exc:
                        if not str(exc).startswith(f"Refusing duplicate {platform} attempt:"):
                            raise
                        prior_status = publish_readiness(ledger, package)[platform]
                        blocked_platforms.append(platform)
                        package["publish_results"][platform] = {
                            "status": "duplicate_blocked",
                            "ledger_status": prior_status,
                        }
                        PACKAGE_FILE.write_text(
                            json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        print(
                            f"{platform}: duplicate blocked by ledger "
                            f"(previous status: {prior_status})."
                        )
                        continue
                    package["publish_results"][platform] = {"status": "request_started"}
                    PACKAGE_FILE.write_text(
                        json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )

                    try:
                        result = await session.call_tool(
                            "execute_zapier_write_action",
                            make_write_arguments(
                                schema,
                                selected_api,
                                action_key,
                                tool_name,
                                payload,
                                connection_id,
                            ),
                        )
                        response_text = _result_text(result)
                        response_metadata = extract_publication_metadata(response_text, platform)
                    except Exception as exc:
                        record_outcome(
                            ledger, fingerprint, platform, "unknown",
                            error=f"{type(exc).__name__}: {str(exc)}",
                        )
                        persist_ledger_checkpoint(ledger)
                        package["publish_results"][platform] = {
                            "status": "unknown",
                            "error_type": type(exc).__name__,
                            "error": str(exc)[:1000],
                        }
                        PACKAGE_FILE.write_text(
                            json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        print(
                            f"{platform}: outcome is unknown after request start. "
                            "Check the platform before any manual retry."
                        )
                        raise RuntimeError(
                            f"{platform} result is unknown; duplicate protection has blocked an automatic retry."
                        ) from exc

                    if getattr(result, "isError", False) or response_metadata["provider_error"]:
                        error_detail = response_text or "Zapier returned an MCP/provider action error."
                        record_outcome(
                            ledger,
                            fingerprint,
                            platform,
                            "unknown",
                            external_id=response_metadata["external_id"],
                            permalink=response_metadata["permalink"],
                            error=error_detail,
                        )
                        persist_ledger_checkpoint(ledger)
                        package["publish_results"][platform] = {
                            "status": "unknown",
                            "external_id": response_metadata["external_id"],
                            "permalink": response_metadata["permalink"],
                            "response": response_text,
                        }
                        PACKAGE_FILE.write_text(
                            json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        print(f"{platform}: provider returned an error; outcome marked unknown.")
                        print(response_text or "(No error details returned.)")
                        failed_platforms.append(platform)
                        continue

                    external_id = response_metadata["external_id"]
                    permalink = response_metadata["permalink"]
                    if not external_id and not permalink:
                        error_detail = (
                            "Zapier returned no recognizable platform post ID or permalink. "
                            "The outcome is unknown; duplicate protection will block retries."
                        )
                        record_outcome(
                            ledger, fingerprint, platform, "unknown",
                            error=error_detail,
                        )
                        persist_ledger_checkpoint(ledger)
                        package["publish_results"][platform] = {
                            "status": "unknown",
                            "response": response_text,
                            "error": error_detail,
                        }
                        PACKAGE_FILE.write_text(
                            json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        print(f"{platform}: no post ID or permalink returned; outcome marked unknown.")
                        failed_platforms.append(platform)
                        continue

                    record_outcome(
                        ledger,
                        fingerprint,
                        platform,
                        "submitted",
                        external_id=external_id,
                        permalink=permalink,
                    )
                    persist_ledger_checkpoint(ledger)
                    submitted_platforms.append(platform)
                    package["publish_results"][platform] = {
                        "status": "submitted",
                        "external_id": external_id,
                        "permalink": permalink,
                        "response": response_text,
                    }
                    PACKAGE_FILE.write_text(
                        json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    print(
                        f"{platform}: platform response received "
                        f"(post ID: {external_id or 'not returned'}; "
                        f"permalink: {permalink or 'not returned'})."
                    )
                    print(response_text or "(Zapier returned no textual result.)")

        if failed_platforms:
            package["status"] = "partial_or_failed"
            package["publishing_enabled"] = bool(submitted_platforms)
            package["safety"]["published"] = False
            package["safety"]["note"] = (
                "Publishing encountered an error or unknown outcome for: "
                + ", ".join(failed_platforms)
                + ". Check the ledger before any manual retry."
            )
            PACKAGE_FILE.write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return 1

        if not submitted_platforms:
            package["status"] = "duplicate_blocked"
            package["publishing_enabled"] = False
            package["safety"]["published"] = False
            package["safety"]["note"] = (
                "No Zapier writes were sent because both platform payloads were already present "
                "in blocking ledger states."
            )
            PACKAGE_FILE.write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print("No provider requests were sent. Duplicate protection blocked both platforms.")
            return 0

        package["status"] = "platform_response_received"
        package["publishing_enabled"] = True
        package["safety"]["published"] = False
        note = (
            "The publishing actions returned platform post identifiers or permalinks. This confirms "
            "provider acceptance, not independent proof of public visibility. Check the recorded "
            "platform links before treating a post as independently verified."
        )
        if blocked_platforms:
            note += " Duplicate content was skipped for: " + ", ".join(blocked_platforms) + "."
        package["safety"]["note"] = note
        PACKAGE_FILE.write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("Platform responses were received. Post IDs and returned permalinks were saved to the publishing ledger.")
        return 0
    except Exception as exc:
        print(f"Publishing stopped: {type(exc).__name__}: {str(exc)[:1000]}")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="Build and validate payloads only; no Zapier write calls.")
    mode.add_argument("--inspect-write-schema", action="store_true", help="Inspect the Zapier write tool schema only.")
    mode.add_argument("--publish", action="store_true", help="Execute real LinkedIn and Instagram Zapier write actions.")
    args = parser.parse_args()

    if args.inspect_write_schema:
        return asyncio.run(inspect_write_schema())

    try:
        package = load_package()
        linkedin = build_linkedin_payload(package)
        linkedin_action, linkedin_tool = linkedin_action_spec(package)
        instagram = build_instagram_payload(package)
        if args.dry_run:
            require_publishing_config()
            print("Publishing dry run passed. No Zapier write action was executed.")
            print("LinkedIn connection: configured")
            print(f"LinkedIn action: {linkedin_tool} ({linkedin_action})")
            print("Instagram connection & numeric Page ID: configured")
            print(f"LinkedIn characters: {len(linkedin['comment'])}")
            if "image_base64" in linkedin:
                print(
                    f"LinkedIn mode: native image upload (base64 JPEG ~{len(linkedin['image_base64']) // 1024} KB; no Cloudinary link card)"
                )
            elif "content__submitted_image_url" in linkedin:
                print(f"LinkedIn mode: link card ({linkedin.get('content__submitted_url', '')})")
            else:
                print("LinkedIn mode: text-only update (no media attached)")
            print(f"Instagram caption characters: {len(instagram['caption'])}")
            print(f"Instagram carousel assets: {len(instagram['media'])}")
            return 0
        if _env("ALLOW_SOCIAL_PUBLISHING") != "YES":
            print("ERROR: publishing requires ALLOW_SOCIAL_PUBLISHING=YES.")
            return 1
        print("REAL PUBLISHING ENABLED: sending one native LinkedIn image post and one Instagram carousel.")
        return asyncio.run(publish_package(package))
    except SystemExit as exc:
        print(f"Publishing validation failed: {exc}")
        return 1
    except Exception as exc:
        print(f"Publishing validation failed: {type(exc).__name__}: {str(exc)[:1000]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
