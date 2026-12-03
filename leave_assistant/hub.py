"""Connects the agent to the leave MCP server.

Each user gets their OWN server process, started with that user's id by this trusted code. The AI model
never chooses whose data it reads. (With an HTTP server later, the same idea is done with a login token.)
"""
import asyncio
import os
import sys
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .agent import run_agent, tools_for_llm
from .bootstrap import ROOT, policy_path
from .policy import load_policy


class AgentHub:
    def __init__(self, llm):
        self.llm = llm
        self.org = load_policy(policy_path())["organization"] or "the company"
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self._connections, self._guard = {}, threading.Lock()

    def _connection(self, user):
        with self._guard:
            entry = self._connections.get(user)
            if entry is None:
                entry = {"ready": threading.Event(), "session": None, "tools": [], "error": None}
                self._connections[user] = entry
                asyncio.run_coroutine_threadsafe(self._run(user, entry), self.loop)
        if not entry["ready"].wait(timeout=60):
            raise RuntimeError("the leave server did not start in time")
        if entry["error"]:
            raise RuntimeError(entry["error"])
        return entry

    async def _run(self, user, entry):
        """Keeps one server process (and its connection) alive for this user."""
        try:
            env = {"LEAVE_USER": user}
            for key in ("LEAVE_DB", "LEAVE_POLICY"):
                if key in os.environ:
                    env[key] = os.environ[key]
            params = StdioServerParameters(command=sys.executable, args=["-m", "leave_assistant.server"],
                                           cwd=str(ROOT), env=env)
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    entry["session"] = session
                    entry["tools"] = tools_for_llm((await session.list_tools()).tools)
                    entry["ready"].set()
                    await asyncio.Event().wait()
        except Exception as e:
            entry["error"] = e
            entry["ready"].set()
            with self._guard:
                self._connections.pop(user, None)

    def ask(self, user, message, history):
        """Returns the assistant's answer as text. Never raises."""
        try:
            entry = self._connection(user)
        except Exception as e:
            return f"The leave server could not start: {e}"

        async def call_tool(name, args):
            result = await entry["session"].call_tool(name, args)
            return "\n".join(c.text for c in result.content if hasattr(c, "text"))

        future = asyncio.run_coroutine_threadsafe(
            run_agent(self.llm, call_tool, entry["tools"], history, message, self.org), self.loop)
        try:
            return future.result(timeout=300).text
        except Exception as e:
            return f"Something went wrong while answering: {e}"
