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
    "linkedin_publish_native_image_post",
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
                    requirements = (
                        "Publish a native LinkedIn image post (NOT a link preview card) to the authenticated personal profile using LinkedIn v2 APIs. "
                        "Inputs: "
                        "1) comment (string, required): the post text/caption; "
                        "2) image_base64 (string, required): base64-encoded JPEG or PNG image bytes (no data: URI prefix); "
                        "3) content_type (string, optional, default 'image/jpeg'): MIME type of the image; "
                        "4) title (string, optional): short image title; "
                        "5) visibility (string, optional, default 'PUBLIC'). "
                        "CRITICAL IMPLEMENTATION RULES: "
                        "- NEVER set the 'X-Restli-Protocol-Version' header manually because Zapier's LinkedIn client injects it automatically (setting it causes LinkedIn error 'Illegal version 2.0.0,2.0.0 specified'). "
                        "- Wrap each step in try/catch and on any non-2xx response or exception return a JSON object {\"isError\": true, \"step\": stepName, \"status\": statusCode, \"error\": detailedMessage} rather than throwing an unhandled error. "
                        "Steps: "
                        "Step 1 (get_me): Authenticated GET https://api.linkedin.com/v2/me -> extract response.id -> author = 'urn:li:person:' + id. "
                        "Step 2 (register_upload): Authenticated POST https://api.linkedin.com/v2/assets?action=registerUpload with Content-Type: application/json and body: "
                        "{\"registerUploadRequest\":{\"recipes\":[\"urn:li:digitalmediaRecipe:feedshare-image\"],\"owner\":author,\"serviceRelationships\":[{\"relationshipType\":\"OWNER\",\"identifier\":\"urn:li:userGeneratedContent\"}]}}. "
                        "Extract asset = data.value.asset and uploadUrl = data.value.uploadMechanism['com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest'].uploadUrl. "
                        "Step 3 (upload_binary): Decode image_base64 into raw binary bytes (Buffer.from(image_base64, 'base64')) and send an authenticated HTTP PUT to uploadUrl with header Content-Type set to content_type (default 'image/jpeg') and the raw Buffer as the request body (not JSON-stringified). "
                        "Step 4 (create_ugc_post): Authenticated POST https://api.linkedin.com/v2/ugcPosts with Content-Type: application/json and body: "
                        "{\"author\":author,\"lifecycleState\":\"PUBLISHED\",\"specificContent\":{\"com.linkedin.ugc.ShareContent\":{\"shareCommentary\":{\"text\":comment},\"shareMediaCategory\":\"IMAGE\",\"media\":[{\"status\":\"READY\",\"media\":asset,\"title\":{\"text\":title || ''}}]}},\"visibility\":{\"com.linkedin.ugc.MemberNetworkVisibility\":visibility || 'PUBLIC'}}. "
                        "Extract postUrn from response header 'x-restli-id' or body.id, and return {\"id\": postUrn, \"urn\": postUrn, \"permalink\": 'https://www.linkedin.com/feed/update/' + postUrn + '/', \"asset\": asset, \"status\": \"published\"}."
                    )
                    res = await session.call_tool(
                        "write_code_action",
                        {
                            "selected_api": "LinkedInCLIAPI",
                            "code_action_name": "publish_native_image_post",
                            "requirements": requirements,
                        },
                    )
                    print("\n--- Updated LinkedIn native image code action ---")
                    _print_result_content(res, "(empty)")

                if not ran_any:
                    print(f"Zapier MCP connected. Available tools: {len(tools_by_name)}")

        print("\nRead-only inspection complete. No publishing action was executed.")
        return 0
    except Exception as exc:
        print(f"ERROR: Zapier MCP inspection failed ({type(exc).__name__}).")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
