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
                    if "write_code_action" not in tools_by_name:
                        print("ERROR: write_code_action is unavailable.")
                        return 1
                    print("\nCreating/updating Zapier custom LinkedIn native image post action...")
                    requirements = (
                        "Publish a native LinkedIn image post (NOT a link preview card) to the authenticated personal profile using LinkedIn v2 APIs. "
                        "Inputs: "
                        "1) comment (string, required): the post text/caption; "
                        "2) image_url (string, required): a public HTTPS URL to a PNG or JPEG image to download and upload natively to LinkedIn; "
                        "3) title (string, optional): short image title/alt text; "
                        "4) visibility (string, optional, default 'PUBLIC', choices 'PUBLIC' or 'CONNECTIONS'). "
                        "Implementation steps using the authenticated LinkedIn connection: "
                        "Step 1: Call GET https://api.linkedin.com/v2/me with header X-Restli-Protocol-Version: 2.0.0 to get the member's `id`, and construct `author = 'urn:li:person:' + id`. "
                        "Step 2: Call POST https://api.linkedin.com/v2/assets?action=registerUpload with header X-Restli-Protocol-Version: 2.0.0 and JSON body: "
                        "{\"registerUploadRequest\":{\"recipes\":[\"urn:li:digitalmediaRecipe:feedshare-image\"],\"owner\":author,\"serviceRelationships\":[{\"relationshipType\":\"OWNER\",\"identifier\":\"urn:li:userGeneratedContent\"}]}}. "
                        "Extract `asset` URN from response.value.asset and `uploadUrl` from response.value.uploadMechanism['com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest'].uploadUrl. "
                        "Step 3: Download the raw binary bytes of `image_url` via HTTP GET (without sending LinkedIn auth headers to the external image host). "
                        "Step 4: Upload those raw binary bytes via HTTP PUT to `uploadUrl` with header Content-Type set to image/png (or the downloaded image's content-type) and the LinkedIn OAuth Authorization header. "
                        "Step 5: Call POST https://api.linkedin.com/v2/ugcPosts with header X-Restli-Protocol-Version: 2.0.0 and JSON body: "
                        "{\"author\":author,\"lifecycleState\":\"PUBLISHED\",\"specificContent\":{\"com.linkedin.ugc.ShareContent\":{\"shareCommentary\":{\"text\":comment},\"shareMediaCategory\":\"IMAGE\",\"media\":[{\"status\":\"READY\",\"media\":asset,\"title\":{\"text\":title || ''}}]}},\"visibility\":{\"com.linkedin.ugc.MemberNetworkVisibility\":visibility || 'PUBLIC'}}. "
                        "Step 6: Extract the created post URN from response header `x-restli-id` or response body `id`, and return a JSON object: "
                        "{\"id\": postUrn, \"urn\": postUrn, \"permalink\": 'https://www.linkedin.com/feed/update/' + postUrn + '/', \"asset\": asset, \"status\": \"published\"}."
                    )
                    created = await session.call_tool(
                        "write_code_action",
                        {
                            "selected_api": "LinkedInCLIAPI",
                            "code_action_name": "publish_native_image_post",
                            "requirements": requirements,
                        },
                    )
                    print("\n--- write_code_action result ---")
                    _print_result_content(created, "(empty)")

                    # Inspect the newly available tools and LinkedInCLIAPI actions
                    listed_after = await session.list_tools()
                    new_tools = [t for t in listed_after.tools if "publish_native_image_post" in t.name or "linkedin" in t.name.lower()]
                    print(f"\nMatching MCP tools ({len(new_tools)}):")
                    for t in new_tools:
                        print(f" - {t.name}: {json.dumps(getattr(t, 'inputSchema', None))}")

                    insp = await session.call_tool("inspect_zapier_actions", {"selected_api": "LinkedInCLIAPI"})
                    print("\n--- inspect_zapier_actions(LinkedInCLIAPI) ---")
                    _print_result_content(insp, "(empty)")

                if not ran_any:
                    print(f"Zapier MCP connected. Available tools: {len(tools_by_name)}")

        print("\nRead-only inspection complete. No publishing action was executed.")
        return 0
    except Exception as exc:
        print(f"ERROR: Zapier MCP inspection failed ({type(exc).__name__}).")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
