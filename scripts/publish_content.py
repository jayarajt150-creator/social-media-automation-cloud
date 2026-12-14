"""Publish a generated LinkedIn native image post and Instagram carousel through Zapier MCP.

Publishing is opt-in and requires --publish plus ALLOW_SOCIAL_PUBLISHING=YES.
Every platform write is claimed and checkpointed in the repository ledger before the Zapier request.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from publishing_ledger import (
    LEDGER_PATH,
    claim_platform,
    load_ledger,
    publish_readiness,
    record_outcome,
    save_ledger,
)
from publishing_notifications import _json_documents, extract_publication_metadata

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_FILE = ROOT / "data" / "publishing" / "latest_content.json"
CONTENT_HISTORY_PATH = ROOT / "data" / "publishing" / "content_history.json"
POST_ARCHIVE_PATH = ROOT / "data" / "publishing" / "post_archive.json"
ZAPIER_MCP_URL = "https://mcp.zapier.com/api/v1/connect"
INSTAGRAM_PAGE_ID_RE = re.compile(r"^\d{5,30}$")

LINKEDIN_REGISTER_UPLOAD_ACTION = "code_action_linkedincliapi__register_image_upload"
LINKEDIN_REGISTER_UPLOAD_TOOL = "linkedin_register_image_upload"
LINKEDIN_UGC_IMAGE_ACTION = "code_action_linkedincliapi__publish_ugc_image_post"
LINKEDIN_UGC_IMAGE_TOOL = "linkedin_publish_ugc_image_post"
LINKEDIN_SHARE_ACTION = "share"
LINKEDIN_SHARE_TOOL = "linkedin_create_share_update"

PRE_CREATION_ERROR_PATTERNS = (
    "unsupported post request. object with id",
    "cannot be blank",
    "missing required",
    "invalid parameter",
    "invalid oauth access token",
    "does not exist, cannot be loaded due to missing permissions",
)


class PrePublishError(RuntimeError):
    """Raised when an error occurs definitively before any social post-creation request is sent."""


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


def linkedin_action_spec(package: dict[str, Any]) -> tuple[str, str]:
    """Return (action_key, tool_name) for LinkedIn based on mode and poster availability."""
    post_mode = _env("LINKEDIN_POST_MODE", "native_image").lower()
    if post_mode == "native_image" and _poster_local_path(package) is not None:
        return (
            _env("LINKEDIN_NATIVE_ACTION", LINKEDIN_UGC_IMAGE_ACTION),
            _env("LINKEDIN_NATIVE_TOOL", LINKEDIN_UGC_IMAGE_TOOL),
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
        title = linkedin.get("hook") or package.get("source_topic", {}).get("title") or ""
        payload: dict[str, Any] = {
            "comment": comment,
            "visibility": "PUBLIC",
            "_native_poster_path": local_poster.relative_to(ROOT).as_posix(),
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


def parse_linkedin_upload_registration(response_text: str) -> dict[str, str]:
    """Extract author URN, asset URN, and pre-signed uploadUrl from register_image_upload response."""
    def _walk_dicts(obj: Any):
        if isinstance(obj, dict):
            yield obj
            for v in obj.values():
                yield from _walk_dicts(v)
        elif isinstance(obj, list):
            for item in obj:
                yield from _walk_dicts(item)

    author = asset = upload_url = None
    for doc in _json_documents(response_text):
        for node in _walk_dicts(doc):
            if not author and isinstance(node.get("author"), str) and node["author"].startswith("urn:li:person:"):
                author = node["author"]
            if not asset and isinstance(node.get("asset"), str) and node["asset"].startswith("urn:li:digitalmediaAsset:"):
                asset = node["asset"]
            if not upload_url and isinstance(node.get("uploadUrl"), str) and node["uploadUrl"].startswith("https://"):
                upload_url = node["uploadUrl"]

    if not (author and asset and upload_url):
        preview = " ".join((response_text or "").split())[:400]
        raise PrePublishError(
            f"LinkedIn image upload registration did not return author, asset, and uploadUrl. Response: {preview}"
        )
    return {"author": author, "asset": asset, "uploadUrl": upload_url}


def upload_bytes_to_linkedin_presigned_url(upload_url: str, poster_path: Path) -> None:
    """PUT raw PNG image bytes directly to LinkedIn's pre-signed dms-uploads URL."""
    if not upload_url.startswith("https://"):
        raise PrePublishError("LinkedIn uploadUrl must be HTTPS.")
    data = poster_path.read_bytes()
    req = urllib.request.Request(
        upload_url,
        data=data,
        headers={
            "Content-Type": "application/octet-stream",
            "User-Agent": "social-media-automation-cloud/2.0",
        },
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            status = getattr(resp, "status", 200)
            if status < 200 or status >= 300:
                raise PrePublishError(f"LinkedIn binary image upload returned HTTP {status}.")
    except urllib.error.HTTPError as exc:
        raise PrePublishError(f"LinkedIn binary image upload failed with HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PrePublishError(f"LinkedIn binary image upload failed ({type(exc).__name__}).") from exc


def is_definite_pre_creation_error(response_text: str, metadata: dict[str, Any]) -> bool:
    """True when the provider definitively rejected the request before creating a post."""
    if metadata.get("external_id") or metadata.get("permalink"):
        return False
    lowered = (response_text or "").lower()
    return any(pattern in lowered for pattern in PRE_CREATION_ERROR_PATTERNS)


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


def upsert_post_archive(package: dict[str, Any], archive_path: Path = POST_ARCHIVE_PATH) -> None:
    """Persist compact copy, source links, and Cloudinary image URLs for dashboard previews."""
    source_topic = package.get("source_topic") if isinstance(package.get("source_topic"), dict) else {}
    topic = str(source_topic.get("title") or "").strip()
    generated_at = str(package.get("generated_at") or "").strip()
    if not topic or not generated_at:
        return

    archive: dict[str, Any] = {"version": 1, "updated_at": "", "items": []}
    if archive_path.is_file():
        try:
            loaded = json.loads(archive_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("items"), list):
                archive = loaded
        except (OSError, json.JSONDecodeError):
            pass

    linkedin = package.get("linkedin") if isinstance(package.get("linkedin"), dict) else {}
    instagram = package.get("instagram") if isinstance(package.get("instagram"), dict) else {}
    raw_urls = source_topic.get("source_urls", [])
    source_urls = [u for u in raw_urls if isinstance(u, str) and u.startswith("https://")] if isinstance(raw_urls, list) else []

    slide_urls = [
        str(asset.get("secure_url"))
        for asset in (instagram.get("cloudinary_assets") or [])
        if isinstance(asset, dict) and isinstance(asset.get("secure_url"), str)
    ]
    slides = [
        {
            "headline": str(slide.get("headline") or "").strip(),
            "body": str(slide.get("body") or "").strip(),
        }
        for slide in (instagram.get("slides") or [])
        if isinstance(slide, dict)
    ]

    record = {
        "topic": topic,
        "generated_at": generated_at,
        "content_pillar": str(source_topic.get("content_pillar") or "").strip(),
        "theme": str(package.get("theme") or "").strip(),
        "source_urls": source_urls,
        "linkedin": {
            "hook": str(linkedin.get("hook") or "").strip(),
            "body": str(linkedin.get("body") or "").strip(),
            "cta": str(linkedin.get("cta") or "").strip(),
            "hashtags": list(linkedin.get("hashtags") or []),
            "poster_url": _poster_cloudinary_url(package),
        },
        "instagram": {
            "caption": str(instagram.get("caption") or "").strip(),
            "hashtags": list(instagram.get("hashtags") or []),
            "slides": slides,
            "slide_urls": slide_urls,
        },
    }

    items = [
        item for item in archive.get("items", [])
        if not (
            isinstance(item, dict)
            and item.get("topic") == topic
            and item.get("generated_at") == generated_at
        )
    ]
    items.append(record)
    items.sort(key=lambda item: str(item.get("generated_at") or ""), reverse=True)
    archive["version"] = 1
    archive["updated_at"] = datetime.now(timezone.utc).isoformat()
    archive["items"] = items[:150]
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    archive_path.write_text(json.dumps(archive, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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


def _run_git_command(arguments: list[str], *, allow_change: bool = False, cwd: Path = ROOT) -> int:
    """Run a quiet git command and avoid leaking credential-bearing stderr."""
    result = subprocess.run(
        arguments,
        cwd=cwd,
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
    """Save ledger/history/archive and commit to publishing-state worktree (or main) in GitHub Actions."""
    in_actions = _env("GITHUB_ACTIONS").lower() == "true"
    if in_actions and _env("GITHUB_REF") != "refs/heads/main":
        raise RuntimeError(
            "Real publishing is restricted to the main branch so duplicate-protection "
            "state is shared with future scheduled runs."
        )

    save_ledger(ledger, LEDGER_PATH)
    if not in_actions:
        return

    worktree_env = _env("PUBLISHING_STATE_WORKTREE")
    worktree_path = Path(worktree_env) if worktree_env else None
    if worktree_path and not worktree_path.is_absolute():
        worktree_path = (ROOT / worktree_path).resolve()

    use_worktree = bool(worktree_path and worktree_path.is_dir())
    git_cwd = worktree_path if use_worktree and worktree_path is not None else ROOT
    target_branch = _env("PUBLISHING_STATE_BRANCH", "publishing-state" if use_worktree else "main")

    source_files = [LEDGER_PATH]
    if CONTENT_HISTORY_PATH.exists():
        source_files.append(CONTENT_HISTORY_PATH)
    if POST_ARCHIVE_PATH.exists():
        source_files.append(POST_ARCHIVE_PATH)

    tracked_paths: list[str] = []
    for src in source_files:
        rel = src.relative_to(ROOT).as_posix()
        if use_worktree and worktree_path is not None:
            dest = worktree_path / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        tracked_paths.append(rel)

    _run_git_command(["git", "config", "user.name", "github-actions[bot]"], cwd=git_cwd)
    _run_git_command([
        "git", "config", "user.email",
        "41898282+github-actions[bot]@users.noreply.github.com",
    ], cwd=git_cwd)
    _run_git_command(["git", "add", "--", *tracked_paths], cwd=git_cwd)
    changed = _run_git_command(
        ["git", "diff", "--cached", "--quiet", "--", *tracked_paths],
        allow_change=True,
        cwd=git_cwd,
    )
    if changed == 0:
        return

    _run_git_command([
        "git", "commit", "-m", "Record social publishing ledger checkpoint [skip ci]",
        "--", *tracked_paths,
    ], cwd=git_cwd)
    for attempt in range(1, 4):
        try:
            _run_git_command(["git", "push", "origin", f"HEAD:refs/heads/{target_branch}"], cwd=git_cwd)
            print(f"Publishing ledger checkpoint committed to {target_branch}.")
            return
        except RuntimeError:
            if attempt == 3:
                raise
            _run_git_command(["git", "pull", "--rebase", "origin", target_branch], cwd=git_cwd)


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


async def _execute_linkedin_native_image_post(
    session: ClientSession,
    schema: dict[str, Any],
    payload: dict[str, Any],
    connection_id: str,
) -> Any:
    """3-step native LinkedIn image post: register upload -> direct binary PUT -> ugcPosts."""
    poster_rel = payload["_native_poster_path"]
    poster_path = (ROOT / poster_rel).resolve()

    # Step 1: Register upload slot via pure-JSON Zapier LinkedIn code action (pre-creation)
    try:
        reg_result = await session.call_tool(
            "execute_zapier_write_action",
            make_write_arguments(
                schema,
                "LinkedInCLIAPI",
                LINKEDIN_REGISTER_UPLOAD_ACTION,
                LINKEDIN_REGISTER_UPLOAD_TOOL,
                {"note": "register native poster upload"},
                connection_id,
            ),
        )
    except Exception as exc:
        raise PrePublishError(f"LinkedIn image upload registration failed: {exc}") from exc

    reg_text = _result_text(reg_result)
    reg_meta = extract_publication_metadata(reg_text, "linkedin")
    if getattr(reg_result, "isError", False) or reg_meta["provider_error"]:
        raise PrePublishError(reg_text or "LinkedIn image upload registration returned an error.")
    reg = parse_linkedin_upload_registration(reg_text)

    # Step 2: Upload raw PNG bytes directly to LinkedIn's pre-signed dms-uploads URL (pre-creation)
    upload_bytes_to_linkedin_presigned_url(reg["uploadUrl"], poster_path)
    print(f"linkedin: uploaded native poster image ({reg['asset']}).")

    # Step 3: Publish native IMAGE ugcPost via pure-JSON Zapier LinkedIn code action
    post_params = {
        "author": reg["author"],
        "asset": reg["asset"],
        "comment": payload["comment"],
        "title": payload.get("title", ""),
        "visibility": payload.get("visibility", "PUBLIC"),
    }
    return await session.call_tool(
        "execute_zapier_write_action",
        make_write_arguments(
            schema,
            "LinkedInCLIAPI",
            LINKEDIN_UGC_IMAGE_ACTION,
            LINKEDIN_UGC_IMAGE_TOOL,
            post_params,
            connection_id,
        ),
    )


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
    upsert_post_archive(package, POST_ARCHIVE_PATH)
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
                        if platform == "linkedin" and "_native_poster_path" in payload:
                            result = await _execute_linkedin_native_image_post(
                                session, schema, payload, connection_id
                            )
                        else:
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
                    except PrePublishError as exc:
                        record_outcome(
                            ledger, fingerprint, platform, "failed",
                            error=f"{type(exc).__name__}: {str(exc)}",
                        )
                        persist_ledger_checkpoint(ledger)
                        package["publish_results"][platform] = {
                            "status": "failed",
                            "error_type": type(exc).__name__,
                            "error": str(exc)[:1000],
                        }
                        PACKAGE_FILE.write_text(
                            json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        print(
                            f"{platform}: failed before post creation ({exc}); marked failed (safe to retry)."
                        )
                        failed_platforms.append(platform)
                        continue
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
                            f"{platform}: outcome is unknown after request start ({type(exc).__name__}: {exc}). "
                            "Check the platform before any manual retry."
                        )
                        failed_platforms.append(platform)
                        continue

                    if getattr(result, "isError", False) or response_metadata["provider_error"]:
                        error_detail = response_text or "Zapier returned an MCP/provider action error."
                        outcome_status = (
                            "failed"
                            if is_definite_pre_creation_error(error_detail, response_metadata)
                            else "unknown"
                        )
                        record_outcome(
                            ledger,
                            fingerprint,
                            platform,
                            outcome_status,
                            external_id=response_metadata["external_id"],
                            permalink=response_metadata["permalink"],
                            error=error_detail,
                        )
                        persist_ledger_checkpoint(ledger)
                        package["publish_results"][platform] = {
                            "status": outcome_status,
                            "external_id": response_metadata["external_id"],
                            "permalink": response_metadata["permalink"],
                            "response": response_text,
                        }
                        PACKAGE_FILE.write_text(
                            json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        print(f"{platform}: provider returned an error; outcome marked {outcome_status}.")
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
            if "_native_poster_path" in linkedin:
                print(
                    f"LinkedIn mode: 3-step native image upload ({linkedin['_native_poster_path']}; zero Cloudinary link card)"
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
