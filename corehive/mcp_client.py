"""MCP client helper — how the agent graph reaches the CoreHive MCP server.

Each call opens a short-lived MCP session over streamable HTTP, calls one
tool, and returns the parsed JSON result. Simple and stateless, which is
exactly what a 2-day build wants. If the MCP server is down, callers get
{"error": ...} instead of an exception so the pipeline degrades gracefully.
"""

import asyncio
import json
import logging

from corehive import config

log = logging.getLogger("corehive.mcp")


async def _call_async(tool_name, arguments):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async with streamablehttp_client(config.MCP_SERVER_URL) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)
            # Prefer structured content; fall back to parsing the text block.
            if getattr(result, "structuredContent", None):
                sc = result.structuredContent
                return sc.get("result", sc) if isinstance(sc, dict) else sc
            for block in result.content or []:
                if getattr(block, "type", "") == "text":
                    try:
                        return json.loads(block.text)
                    except (json.JSONDecodeError, TypeError):
                        return {"text": block.text}
            return {"error": "empty MCP result"}


def call_tool(tool_name, arguments):
    """Synchronous wrapper used by Bolt listener threads."""
    try:
        return asyncio.run(_call_async(tool_name, arguments))
    except Exception as e:  # noqa: BLE001 - never let external data kill the pipeline
        log.warning("MCP tool %s failed: %s", tool_name, e)
        return {"error": f"MCP server unavailable or tool failed: {e}"}
