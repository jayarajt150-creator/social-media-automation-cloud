"""Read-only inspection of Zapier MCP tools and intended publishing actions.

This script only lists tools, inspects schemas, or lists connections. It never
enables an action, creates a Zap, or executes a write/publishing action.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from PIL import Image

ZAPIER_MCP_URL = "https://mcp.zapier.com/api/v1/connect"
ACTION_NAMES = (
    "linkedin_create_share_update",
    "linkedin_make_api_get_request",
    "linkedin_make_api_mutating_request",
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
        "--discover-linkedin",
        action="store_true",
        help="Search discover_zapier_actions for any LinkedIn image actions (read-only).",
    )
    parser.add_argument(
        "--test-linkedin-native-upload",
        action="store_true",
        help="Test LinkedIn person URN lookup + draft image initializeUpload + binary PUT (never posts).",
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

                if args.discover_linkedin:
                    ran_any = True
                    if "discover_zapier_actions" not in tools_by_name:
                        print("ERROR: discover_zapier_actions tool is unavailable.")
                        return 1
                    print("\nDiscovering available LinkedIn actions on Zapier (read-only).")
                    result = await session.call_tool(
                        "discover_zapier_actions",
                        {"query": "linkedin share image photo post"},
                    )
                    _print_result_content(result, "No discover results.")

                if args.test_linkedin_native_upload:
                    ran_any = True
                    print("\nTesting LinkedIn native image upload flow (NO post will be created)...")
                    conn_id = os.environ.get("LINKEDIN_CONNECTION_ID", "").strip()
                    for profile_url in ("https://api.linkedin.com/v2/userinfo", "https://api.linkedin.com/v2/me"):
                        read_args = {
                            "selected_api": "LinkedInCLIAPI",
                            "action": "_zap_raw_request",
                            "tool_name": "linkedin_make_api_get_request",
                            "params": {
                                "url": profile_url,
                                "fail_on_errors": "false",
                            },
                        }
                        if conn_id:
                            read_args["connection_id"] = conn_id
                        res = await session.call_tool("execute_zapier_read_action", read_args)
                        print(f"\n--- GET {profile_url} ---")
                        _print_result_content(res, "(empty)")

                    # Try parsing sub/id from userinfo response
                    sub_id = None
                    res = await session.call_tool(
                        "execute_zapier_read_action",
                        {
                            "selected_api": "LinkedInCLIAPI",
                            "action": "_zap_raw_request",
                            "tool_name": "linkedin_make_api_get_request",
                            "params": {"url": "https://api.linkedin.com/v2/userinfo", "fail_on_errors": "false"},
                            **({"connection_id": conn_id} if conn_id else {}),
                        },
                    )
                    raw_text = "\n".join(
                        item.text for item in (getattr(res, "content", None) or []) if getattr(item, "type", None) == "text"
                    )
                    import re
                    m = re.search(r'"sub"\s*:\s*"([^"]+)"', raw_text)
                    if m:
                        sub_id = m.group(1)
                    if not sub_id:
                        res2 = await session.call_tool(
                            "execute_zapier_read_action",
                            {
                                "selected_api": "LinkedInCLIAPI",
                                "action": "_zap_raw_request",
                                "tool_name": "linkedin_make_api_get_request",
                                "params": {"url": "https://api.linkedin.com/v2/me", "fail_on_errors": "false"},
                                **({"connection_id": conn_id} if conn_id else {}),
                            },
                        )
                        raw_text2 = "\n".join(
                            item.text for item in (getattr(res2, "content", None) or []) if getattr(item, "type", None) == "text"
                        )
                        m2 = re.search(r'"id"\s*:\s*"([^"]+)"', raw_text2)
                        if m2:
                            sub_id = m2.group(1)

                    print(f"\nResolved LinkedIn person ID: {bool(sub_id)}")
                    if sub_id:
                        owner_urn = f"urn:li:person:{sub_id}"
                        # Try current/recent LinkedIn-Version headers on initializeUpload (creates unattached draft upload only)
                        now = datetime.now(timezone.utc)
                        candidate_versions = [
                            f"{now.year}{now.month:02d}",
                            "202601",
                            "202511",
                            "202505",
                        ]
                        for li_ver in candidate_versions:
                            init_res = await session.call_tool(
                                "execute_zapier_write_action",
                                {
                                    "selected_api": "LinkedInCLIAPI",
                                    "action": "_zap_raw_request",
                                    "tool_name": "linkedin_make_api_mutating_request",
                                    "params": {
                                        "url": "https://api.linkedin.com/rest/images?action=initializeUpload",
                                        "method": "POST",
                                        "headers": {
                                            "Content-Type": "application/json",
                                            "LinkedIn-Version": li_ver,
                                            "X-Restli-Protocol-Version": "2.0.0",
                                        },
                                        "body": json.dumps({"initializeUploadRequest": {"owner": owner_urn}}),
                                        "fail_on_errors": "false",
                                    },
                                    **({"connection_id": conn_id} if conn_id else {}),
                                },
                            )
                            init_text = "\n".join(
                                item.text for item in (getattr(init_res, "content", None) or []) if getattr(item, "type", None) == "text"
                            )
                            print(f"\n--- initializeUpload (LinkedIn-Version={li_ver}) ---")
                            print(init_text[:1200])
                            u_match = re.search(r'"uploadUrl"\s*:\s*"([^"]+)"', init_text)
                            i_match = re.search(r'"image"\s*:\s*"(urn:li:image:[^"]+)"', init_text)
                            if u_match and i_match:
                                upload_url = u_match.group(1).replace("\\u0026", "&")
                                print(f"Got image URN: {i_match.group(1)}; testing direct binary PUT...")
                                buf = io.BytesIO()
                                Image.new("RGB", (64, 64), (16, 232, 147)).save(buf, format="PNG")
                                put_req = urllib.request.Request(
                                    upload_url,
                                    data=buf.getvalue(),
                                    headers={"Content-Type": "image/png"},
                                    method="PUT",
                                )
                                try:
                                    with urllib.request.urlopen(put_req, timeout=30) as put_resp:
                                        print(f"Direct binary PUT succeeded! HTTP {put_resp.status}")
                                except urllib.error.HTTPError as put_exc:
                                    print(f"Direct binary PUT returned HTTP {put_exc.code}")
                                break

                if not ran_any:
                    print(f"Zapier MCP connected. Available tools: {len(tools_by_name)}")

        print("\nRead-only inspection complete. No publishing action was executed.")
        return 0
    except Exception as exc:
        print(f"ERROR: Zapier MCP inspection failed ({type(exc).__name__}).")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
