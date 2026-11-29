"""Publish a generated LinkedIn update and Instagram carousel through Zapier MCP.

Publishing is opt-in and requires --publish plus ALLOW_SOCIAL_PUBLISHING=YES.
Every platform write is claimed and checkpointed in the repository ledger before the Zapier request.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from publishing_ledger import (
    LEDGER_PATH,
    claim_platform,
    load_ledger,
    publish_readiness,
    record_outcome,
    save_ledger,
)
from publishing_notifications import extract_publication_metadata

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_FILE = ROOT / "data" / "publishing" / "latest_content.json"
ZAPIER_MCP_URL = "https://mcp.zapier.com/api/v1/connect"

LINKEDIN_TOOL = os.environ.get("LINKEDIN_TOOL", "linkedin_create_share_update").strip()
INSTAGRAM_TOOL = os.environ.get("INSTAGRAM_TOOL", "instagram_for_business_publish_photo_s").strip()
LINKEDIN_CONNECTION_ID = os.environ.get("LINKEDIN_CONNECTION_ID", "").strip() or "02b3a2a4-8488-8a31-84fc-e306af78ef2c"
INSTAGRAM_CONNECTION_ID = os.environ.get("INSTAGRAM_CONNECTION_ID", "").strip() or "02cb3f55-3d8f-800b-b50d-256c33e8367e"
INSTAGRAM_PAGE_ID = os.environ.get("INSTAGRAM_PAGE_ID", "").strip() or "17841480650886012"


def load_package() -> dict[str, Any]:
    if not PACKAGE_FILE.is_file():
        raise FileNotFoundError("Generated content package is missing.")
    package = json.loads(PACKAGE_FILE.read_text(encoding="utf-8"))
    if not isinstance(package, dict):
        raise ValueError("Generated content package must be a JSON object.")
    if package.get("status") != "generated_not_published":
        raise ValueError("Content package is not in the expected generated state.")
    return package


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

    payload: dict[str, Any] = {"comment": comment, "visibility__code": "anyone"}

    # Attach dedicated LinkedIn poster Cloudinary image (fallback to Slide 1 cover if absent)
    poster_asset = linkedin.get("cloudinary_asset")
    poster_image_url = None
    if isinstance(poster_asset, dict):
        url = poster_asset.get("secure_url")
        if isinstance(url, str) and url.startswith("https://res.cloudinary.com/"):
            poster_image_url = url

    if not poster_image_url:
        instagram = package.get("instagram")
        assets = instagram.get("cloudinary_assets") if isinstance(instagram, dict) else None
        if isinstance(assets, list) and len(assets) > 0 and isinstance(assets[0], dict):
            url = assets[0].get("secure_url")
            if isinstance(url, str) and url.startswith("https://res.cloudinary.com/"):
                poster_image_url = url

    if poster_image_url:
        payload["content__submitted_image_url"] = poster_image_url
        title = linkedin.get("hook") or package.get("source_topic", {}).get("title")
        if isinstance(title, str) and title.strip():
            payload["content__title"] = title.strip()[:200]
        description = linkedin.get("body") or linkedin.get("hook")
        if isinstance(description, str) and description.strip():
            payload["content__description"] = description.strip()[:256]
        # Deliberately omit content__submitted_url to avoid rendering an external article
        # or newsletter preview card. This posts the asset directly as a poster image.

    return payload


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
    page_id = os.environ.get("INSTAGRAM_PAGE_ID", "").strip() or INSTAGRAM_PAGE_ID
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
        raise RuntimeError(
            f"Could not persist the publishing ledger: git {command} exited "
            f"with code {result.returncode}. No new Zapier request should be sent."
        )
    return result.returncode


def persist_ledger_checkpoint(ledger: dict[str, Any]) -> None:
    """Save the ledger locally and commit it to main when running in GitHub Actions."""
    in_actions = os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true"
    if in_actions and os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise RuntimeError(
            "Real publishing is restricted to the main branch so duplicate-protection "
            "state is shared with future scheduled runs."
        )

    save_ledger(ledger, LEDGER_PATH)
    if not in_actions:
        return

    relative_path = LEDGER_PATH.relative_to(ROOT).as_posix()
    _run_git_command(["git", "config", "user.name", "github-actions[bot]"])
    _run_git_command([
        "git", "config", "user.email",
        "41898282+github-actions[bot]@users.noreply.github.com",
    ])
    _run_git_command(["git", "add", "--", relative_path])
    changed = _run_git_command(
        ["git", "diff", "--cached", "--quiet", "--", relative_path],
        allow_change=True,
    )
    if changed == 0:
        return

    _run_git_command([
        "git", "commit", "-m", "Record social publishing ledger checkpoint",
        "--", relative_path,
    ])
    # Push the checkpoint before any provider write. If this fails, publishing stops.
    _run_git_command(["git", "push", "origin", "HEAD:refs/heads/main"])
    print("Publishing ledger checkpoint committed to main.")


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
    token = os.environ.get("ZAPIER_MCP_TOKEN", "").strip()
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
    token = os.environ.get("ZAPIER_MCP_TOKEN", "").strip()
    if not token:
        print("ERROR: ZAPIER_MCP_TOKEN is not configured.")
        return 1

    linkedin_payload = build_linkedin_payload(package)
    instagram_payload = build_instagram_payload(package)
    # An unreadable ledger is a hard stop. Never assume an empty ledger on parse errors.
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
                effective_linkedin_conn = os.environ.get("LINKEDIN_CONNECTION_ID", "").strip() or LINKEDIN_CONNECTION_ID
                effective_instagram_conn = os.environ.get("INSTAGRAM_CONNECTION_ID", "").strip() or INSTAGRAM_CONNECTION_ID
                if (
                    effective_linkedin_conn == "02b3a2a4-8488-8a31-84fc-e306af78ef2c"
                    or effective_instagram_conn == "02cb3f55-3d8f-800b-b50d-256c33e8367e"
                ):
                    print(
                        "NOTICE: Using default author Zapier connection IDs. "
                        "If publishing fails with 401/404, configure LINKEDIN_CONNECTION_ID, "
                        "INSTAGRAM_CONNECTION_ID, and INSTAGRAM_PAGE_ID in GitHub Secrets."
                    )
                for platform, action, payload, connection_id in (
                    ("linkedin", LINKEDIN_TOOL, linkedin_payload, effective_linkedin_conn),
                    ("instagram", INSTAGRAM_TOOL, instagram_payload, effective_instagram_conn),
                ):
                    # Claim + remote checkpoint must succeed before the external write begins.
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
                                "LinkedInCLIAPI" if platform == "linkedin" else "InstagramBusinessCLIAPI",
                                "share" if platform == "linkedin" else "publish_media_v2",
                                action,
                                payload,
                                connection_id,
                            ),
                        )
                        response_text = _result_text(result)
                        response_metadata = extract_publication_metadata(response_text, platform)
                    except Exception as exc:
                        # The provider may have completed the post before a timeout or
                        # connection error reached this runner. Unknown must block retries.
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
                        # A provider error is not proof that no post was created.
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
                        return 1

                    # Require a provider-issued post ID or platform permalink.
                    # A transport-level success without either is not enough evidence.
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
                        return 1

                    # A provider-issued ID/permalink confirms the API response was
                    # accepted, but is not independent proof of public visibility.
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
        instagram = build_instagram_payload(package)
        if args.dry_run:
            print("Publishing dry run passed. No Zapier write action was executed.")
            print(f"LinkedIn target: connected account Jayaraj T ({LINKEDIN_CONNECTION_ID})")
            print(f"Instagram target: @_jayworks_ (Page ID {INSTAGRAM_PAGE_ID})")
            print(f"LinkedIn characters: {len(linkedin['comment'])}")
            if "content__submitted_image_url" in linkedin:
                print(f"LinkedIn poster image attached: {linkedin['content__submitted_image_url']}")
                if "content__description" in linkedin:
                    print(f"LinkedIn poster description: {linkedin['content__description'][:80]}...")
            else:
                print("LinkedIn mode: text-only update (no media attached)")
            print(f"Instagram caption characters: {len(instagram['caption'])}")
            print(f"Instagram carousel assets: {len(instagram['media'])}")
            return 0
        if os.environ.get("ALLOW_SOCIAL_PUBLISHING", "").strip() != "YES":
            print("ERROR: publishing requires ALLOW_SOCIAL_PUBLISHING=YES.")
            return 1
        print("REAL PUBLISHING ENABLED: sending one LinkedIn update and one Instagram carousel.")
        return asyncio.run(publish_package(package))
    except Exception as exc:
        print(f"Publishing validation failed: {type(exc).__name__}: {str(exc)[:1000]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
