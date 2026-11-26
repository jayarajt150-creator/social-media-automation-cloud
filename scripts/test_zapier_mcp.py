"""Read-only connectivity test for Zapier MCP.

This script initializes an MCP session and lists available tool names.
It never calls tools/call and never prints credentials or tool arguments.
"""
from __future__ import annotations

import asyncio
import os
import sys

from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ZAPIER_MCP_URL = "https://mcp.zapier.com/api/v1/connect"


async def main() -> int:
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

        names = sorted(tool.name for tool in result.tools)
        print(f"Zapier MCP connection successful. Tools discovered: {len(names)}")
        for name in names:
            print(f"- {name}")
        print("Read-only check complete. No Zapier tools were executed.")
        return 0
    except Exception as exc:
        # Avoid printing exception details because they may contain request metadata.
        print(f"ERROR: Zapier MCP connection/discovery failed ({type(exc).__name__}).")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
