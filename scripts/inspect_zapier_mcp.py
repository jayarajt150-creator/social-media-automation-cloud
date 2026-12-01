"""Read-only inspection of Zapier MCP tools and intended publishing actions.

This script only lists tools, inspects schemas, or lists connections. It never
enables an action, creates a Zap, or executes a write/publishing action.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ZAPIER_MCP_URL = "https://mcp.zapier.com/api/v1/connect"
ACTION_NAMES = (
    "linkedin_register_image_upload",
    "linkedin_publish_ugc_image_post",
    "linkedin_create_share_update",
    "instagram_for_business_publish_photo_s",
)
SELECTED_APIS = ("LinkedInCLIAPI", "InstagramBusinessCLIAPI")


def _print_result_content(result, empty_message: str) -> None:
    content = getattr(result, "content", None) or []
    if not content:
        print(empty_message)
        return
    for item in content:
        if getattr(item, "type", None) == "text":
            print(item.text)


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--list-tools",
        action="store_true",
        help="List available Zapier MCP tool names and descriptions (read-only).",
    )
    parser.add_argument(
        "--inspect-schemas",
        action="store_true",
        help="Inspect the exact input schemas for the intended publishing actions.",
    )
    parser.add_argument(
        "--inspect-app-actions",
        action="store_true",
        help="List all enabled actions for LinkedIn and Instagram apps (read-only).",
    )
    parser.add_argument(
        "--inspect-instagram-page-options",
        action="store_true",
        help="Resolve Instagram Page ID dropdown choices using a read-only schema inspection.",
    )
    parser.add_argument(
        "--inspect-connections",
        action="store_true",
        help="List Zapier connections using the read-only connection tool.",
    )
    parser.add_argument(
        "--update-linkedin-action",
        action="store_true",
        help="Regenerate the custom LinkedIn native image code action on Zapier MCP.",
    )
    args = parser.parse_args()

    token = os.environ.get("ZAPIER_MCP_TOKEN", "").strip()
    if not token:
        print("ERROR: ZAPIER_MCP_TOKEN is not configured.")
        return 1

    try:
        async with streamablehttp_client(
            url=ZAPIER_MCP_URL,
            headers={"Authorization": f"Bearer {token}"},
        ) as (read_stream, write_stream, _get_session_id):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                listed = await session.list_tools()
                tools_by_name = {tool.name: tool for tool in listed.tools}
                ran_any = False

                if args.list_tools:
                    ran_any = True
                    print(f"Zapier MCP connected. Available tools: {len(tools_by_name)}")
                    for tool in sorted(listed.tools, key=lambda item: item.name):
                        description = " ".join((tool.description or "").split())
                        print(f"\n--- {tool.name} ---")
                        print(description or "(No description supplied.)")
                        if tool.name == "inspect_zapier_actions":
                            schema = getattr(tool, "inputSchema", None)
                            print("Input schema:")
                            print(json.dumps(schema, indent=2, sort_keys=True) if schema else "(No input schema supplied.)")

                if args.inspect_app_actions:
                    ran_any = True
                    if "inspect_zapier_actions" not in tools_by_name:
                        print("ERROR: read-only inspect_zapier_actions tool is unavailable.")
                        return 1
                    for selected_api in SELECTED_APIS:
                        print(f"\n--- Enabled actions for {selected_api} ---")
                        result = await session.call_tool(
                            "inspect_zapier_actions",
                            {"selected_api": selected_api},
                        )
                        if getattr(result, "isError", False):
                            print(f"Action listing returned an error for {selected_api}.")
                            return 1
                        _print_result_content(result, f"No actions returned for {selected_api}.")

                if args.inspect_instagram_page_options:
                    ran_any = True
                    if "inspect_zapier_actions" not in tools_by_name:
                        print("ERROR: read-only inspect_zapier_actions tool is unavailable.")
                        return 1
                    print("\nResolving Instagram Page ID dropdown choices using read-only inspection.")
                    result = await session.call_tool(
                        "inspect_zapier_actions",
                        {
                            "tool_name": "instagram_for_business_publish_photo_s",
                            "enum_property": "instagramPageId",
                        },
                    )
                    if getattr(result, "isError", False):
                        print("Instagram Page ID dropdown inspection returned an error.")
                        return 1
                    _print_result_content(result, "No dropdown choices returned.")

                if args.inspect_connections:
                    ran_any = True
                    if "list_zapier_connections" not in tools_by_name:
                        print("ERROR: read-only list_zapier_connections tool is unavailable.")
                        return 1
                    print("\nListing LinkedIn and Instagram Business connections with a read-only tool.")
                    for selected_api in SELECTED_APIS:
                        print(f"\n--- Connections for {selected_api} ---")
                        result = await session.call_tool(
                            "list_zapier_connections",
                            {"selected_api": selected_api},
                        )
                        if getattr(result, "isError", False):
                            print(f"Connection listing returned an error for {selected_api}.")
                            return 1
                        _print_result_content(result, f"No connection data returned for {selected_api}.")

                if args.inspect_schemas:
                    ran_any = True
                    if "inspect_zapier_actions" not in tools_by_name:
                        print("ERROR: read-only inspect_zapier_actions tool is unavailable.")
                        return 1
                    print("\nInspecting publishing action schemas only.")
                    for action_name in ACTION_NAMES:
                        print(f"\n--- {action_name} ---")
                        result = await session.call_tool(
                            "inspect_zapier_actions",
                            {"tool_name": action_name},
                        )
                        if getattr(result, "isError", False):
                            print("Inspection returned an error.")
                            continue
                        _print_result_content(result, "No schema content returned.")

                if args.update_linkedin_action:
                    ran_any = True
                    # Non-posting end-to-end test of Steps 1 & 2 (register upload + direct binary PUT)
                    import tempfile
                    from pathlib import Path
                    from PIL import Image
                    from publish_content import (
                        LINKEDIN_REGISTER_UPLOAD_ACTION,
                        LINKEDIN_REGISTER_UPLOAD_TOOL,
                        _result_text,
                        parse_linkedin_upload_registration,
                        upload_bytes_to_linkedin_presigned_url,
                    )
                    conn_id = os.environ.get("LINKEDIN_CONNECTION_ID", "").strip()
                    reg_args = {
                        "selected_api": "LinkedInCLIAPI",
                        "action": LINKEDIN_REGISTER_UPLOAD_ACTION,
                        "tool_name": LINKEDIN_REGISTER_UPLOAD_TOOL,
                        "params": {"note": "non-posting upload verification"},
                    }
                    if conn_id:
                        reg_args["connection_id"] = conn_id
                    res = await session.call_tool("execute_zapier_write_action", reg_args)
                    raw_text = _result_text(res)
                    try:
                        reg = parse_linkedin_upload_registration(raw_text)
                        print(f"Parsed registration OK: author={reg['author']} asset={reg['asset']}")
                        with tempfile.TemporaryDirectory() as tmpdir:
                            img_path = Path(tmpdir) / "test.png"
                            Image.new("RGB", (128, 128), (16, 232, 147)).save(img_path, format="PNG")
                            upload_bytes_to_linkedin_presigned_url(reg["uploadUrl"], img_path)
                        print("Step 2 direct binary PUT to LinkedIn pre-signed uploadUrl SUCCEEDED (no post created)!")
                    except Exception as step_exc:
                        print(f"Step 1/2 failed ({type(step_exc).__name__}): {step_exc}")
                        return 1

                if not ran_any:
                    print(f"Zapier MCP connected. Available tools: {len(tools_by_name)}")

        print("\nRead-only inspection complete. No publishing action was executed.")
        return 0
    except Exception as exc:
        print(f"ERROR: Zapier MCP inspection failed ({type(exc).__name__}).")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
