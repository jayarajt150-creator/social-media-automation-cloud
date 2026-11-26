"""Read-only Zapier MCP inspection.

Initializes the MCP session, lists available tool names, and prints schemas for
specific read-only discovery tools. It never invokes any Zapier tool.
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
SCHEMA_TARGETS = {
    "list_zapier_connections",
    "discover_zapier_actions",
    "inspect_zapier_actions",
}


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--inspect-schemas",
        action="store_true",
        help="Print schemas for the approved read-only inspection tools.",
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
                result = await session.list_tools()

        tools_by_name = {tool.name: tool for tool in result.tools}
        names = sorted(tools_by_name)
        print(f"Zapier MCP connection successful. Tools discovered: {len(names)}")
        for name in names:
            print(f"- {name}")

        if args.inspect_schemas:
            print("\nApproved read-only tool input schemas:")
            for name in sorted(SCHEMA_TARGETS):
                tool = tools_by_name.get(name)
                if tool is None:
                    print(f"\\n{name}: NOT AVAILABLE")
                    continue
                print(f"\\n{name}:")
                schema = tool.inputSchema or {}
                required = schema.get("required", [])
                properties = schema.get("properties", {})
                print("Required fields: " + (", ".join(required) if required else "none"))
                if not properties:
                    print("Input fields: none")
                for field, details in properties.items():
                    field_type = details.get("type", "unspecified")
                    description = details.get("description", "")
                    print(f"- {field} ({field_type})" + (f": {description}" if description else ""))

        print("\nSchema inspection complete. No Zapier tools were executed.")
        return 0
    except Exception as exc:
        # Avoid printing exception details because they may contain request metadata.
        print(f"ERROR: Zapier MCP connection/inspection failed ({type(exc).__name__}).")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
