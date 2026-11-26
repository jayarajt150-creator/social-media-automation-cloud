"""Publish a generated LinkedIn update and Instagram carousel through Zapier MCP.

Publishing is opt-in and requires --publish plus ALLOW_SOCIAL_PUBLISHING=YES.
This script intentionally does not implement a duplicate-prevention ledger.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_FILE = ROOT / "data" / "publishing" / "latest_content.json"
ZAPIER_MCP_URL = "https://mcp.zapier.com/api/v1/connect"

LINKEDIN_TOOL = "linkedin_create_share_update"
INSTAGRAM_TOOL = "instagram_for_business_publish_photo_s"
LINKEDIN_CONNECTION_ID = "02b3a2a4-8488-8a31-84fc-e306af78ef2c"
INSTAGRAM_CONNECTION_ID = "02cb3f55-3d8f-800b-b50d-256c33e8367e"
INSTAGRAM_PAGE_ID = "17841480650886012"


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
    return {"comment": comment, "visibility__code": "anyone"}


def build_instagram_payload(package: dict[str, Any]) -> dict[str, Any]:
    instagram = package.get("instagram")
    if not isinstance(instagram, dict):
        raise ValueError("Instagram content is missing.")
    if package.get("safety", {}).get("cloudinary_uploaded") is not True:
        raise ValueError("Instagram carousel images have not been uploaded to Cloudinary.")
    assets = instagram.get("cloudinary_assets")
    if not isinstance(assets, list) or len(assets) != 6:
        raise ValueError("Instagram publishing requires exactly six Cloudinary assets.")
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
    return {
        "media": urls,
        "caption": caption,
        "instagramPageId": INSTAGRAM_PAGE_ID,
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

                for platform, action, payload, connection_id in (
                    ("linkedin", LINKEDIN_TOOL, linkedin_payload, LINKEDIN_CONNECTION_ID),
                    ("instagram", INSTAGRAM_TOOL, instagram_payload, INSTAGRAM_CONNECTION_ID),
                ):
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
                        if getattr(result, "isError", False):
                            package["publish_results"][platform] = {
                                "status": "failed",
                                "response": response_text,
                            }
                            PACKAGE_FILE.write_text(
                                json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8",
                            )
                            print(f"{platform}: Zapier returned an action error.")
                            print(response_text or "(No error details returned.)")
                            return 1
                        package["publish_results"][platform] = {
                            "status": "submitted_to_zapier",
                            "response": response_text,
                        }
                        PACKAGE_FILE.write_text(
                            json.dumps(package, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        print(f"{platform}: Zapier action returned without an MCP error.")
                        print(response_text or "(Zapier returned no textual result.)")
                    except Exception as exc:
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
                            f"{platform}: result is unknown after request start. "
                            "Check the platform before manually retrying."
                        )
                        raise

        package["status"] = "submitted_to_zapier"
        package["publishing_enabled"] = True
        package["safety"]["published"] = False
        package["safety"]["note"] = (
            "Zapier returned without MCP errors for both publishing actions; verify the posts on each platform. "
            "No duplicate-prevention ledger is used by this publisher."
        )
        PACKAGE_FILE.write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("Both platform actions were submitted to Zapier. Verify the posts on LinkedIn and Instagram.")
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
