"""Tests the server the way a real AI app would: over MCP, with the real mcp library.

    python try_client.py

It starts the server, lists the tools, and calls the read-only ones as a test user.
"""
import asyncio
import json
import pathlib
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = pathlib.Path(__file__).resolve().parent


async def main():
    db = pathlib.Path(tempfile.mkdtemp()) / "try.db"          # a throw-away database
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "leave_assistant.server"], cwd=str(ROOT),
        env={"LEAVE_USER": "test-user", "LEAVE_DB": str(db)})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            print("Tools:", [t.name for t in tools])

            async def call(name, args=None):
                result = await session.call_tool(name, args or {})
                return "\n".join(c.text for c in result.content if hasattr(c, "text"))

            print("\nget_today ->", await call("get_today"))
            print("\nget_my_balance ->", (await call("get_my_balance"))[:300], "...")
            out = json.loads(await call("preview_leave", {
                "leave_type": "Casual leave/Wellness leaves (CL/WL)", "start_date": "next friday"}))
            print("\npreview_leave ->", "allowed" if out["allowed"] else out["reasons"],
                  "|", out.get("start_date"), "to", out.get("end_date"), "|", out.get("working_days"), "day(s)")
            bad = json.loads(await call("preview_leave", {"leave_type": "vacation", "start_date": "tomorrow"}))
            print("preview_leave (unknown type) ->", bad["reasons"][0])
            print("\nlist_my_leaves ->", await call("list_my_leaves"))


asyncio.run(main())
