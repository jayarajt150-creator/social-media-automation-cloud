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
    "linkedin_create_share_update",
    "instagram_for_business_publish_photo_s",
)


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
        "--inspect-instagram-page-options",
        action="store_true",
        help="Resolve Instagram Page ID dropdown choices using a read-only schema inspection.",
    )
    parser.add_argument(
        "--inspect-connections",
        action="store_true",
        help="List Zapier connections using the read-only connection tool.",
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

                if args.list_tools:
                    print(f"Zapier MCP connected. Available tools: {len(tools_by_name)}")
                    for tool in sorted(listed.tools, key=lambda item: item.name):
                        description = " ".join((tool.description or "").split())
                        print(f"\\n--- {tool.name} ---")
                        print(description or "(No description supplied.)")
                        if tool.name == "inspect_zapier_actions":
                            schema = getattr(tool, "inputSchema", None)
                            print("Input schema:")
                            print(json.dumps(schema, indent=2, sort_keys=True) if schema else "(No input schema supplied.)")
                    print("\\nRead-only tool discovery complete. No action was executed.")
                    return 0

                if args.inspect_instagram_page_options:
                    tool_name = "inspect_zapier_actions"
                    if tool_name not in tools_by_name:
                        print(f"ERROR: read-only {tool_name} tool is unavailable.")
                        return 1
                    print("Resolving Instagram Page ID dropdown choices using read-only inspection.")
                    result = await session.call_tool(
                        tool_name,
                        {
                            "tool_name": "instagram_for_business_publish_photo_s",
                            "enum_property": "instagramPageId",
                        },
                    )
                    if getattr(result, "isError", False):
                        print("Instagram Page ID dropdown inspection returned an error.")
                        return 1
                    for item in getattr(result, "content", []):
                        if getattr(item, "type", None) == "text":
                            print(item.text)
                    if not getattr(result, "content", None):
                        print("No dropdown choices returned.")
                    print("\\nRead-only dropdown inspection complete. No publishing action was executed.")
                    return 0

                if args.inspect_connections:
                    tool_name = "list_zapier_connections"
                    if tool_name not in tools_by_name:
                        print(f"ERROR: read-only {tool_name} tool is unavailable.")
                        return 1
                    print("Zapier MCP connected. Listing LinkedIn and Instagram Business connections with a read-only tool.")
                    selected_apis = ("LinkedInCLIAPI", "InstagramBusinessCLIAPI")
                    for selected_api in selected_apis:
                        print(f"\\n--- Connections for {selected_api} ---")
                        result = await session.call_tool(
                            tool_name,
                            {"selected_api": selected_api},
                        )
                        if getattr(result, "isError", False):
                            print(f"Connection listing returned an error for {selected_api}.")
                            return 1
                        for item in getattr(result, "content", []):
                            if getattr(item, "type", None) == "text":
                                print(item.text)
                        if not getattr(result, "content", None):
                            print(f"No connection data returned for {selected_api}.")
                    print("\\nRead-only connection listing complete. No publishing action was executed.")
                    return 0

                if not args.inspect_schemas:
                    print(f"Zapier MCP connected. Available tools: {len(tools_by_name)}")
                    return 0

                if "inspect_zapier_actions" not in tools_by_name:
                    print("ERROR: read-only inspect_zapier_actions tool is unavailable.")
                    return 1

                print("Zapier MCP connected. Inspecting action schemas only.")
                for action_name in ACTION_NAMES:
                    print(f"\\n--- {action_name} ---")
                    result = await session.call_tool(
                        "inspect_zapier_actions",
                        {"tool_name": action_name},
                    )
                    if getattr(result, "isError", False):
                        print("Inspection returned an error.")
                        continue
                    for item in getattr(result, "content", []):
                        if getattr(item, "type", None) == "text":
                            print(item.text)
                    if not getattr(result, "content", None):
                        print("No schema content returned.")

        print("\\nRead-only inspection complete. No publishing action was executed.")
        return 0
    except Exception as exc:
        print(f"ERROR: Zapier MCP inspection failed ({type(exc).__name__}).")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
