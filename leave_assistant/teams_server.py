"""Stand-alone MCP server that exposes only the Teams tools.

Run:  python leave_assistant/teams_server.py
Use this if you do not want to touch the existing server.py. VS Code starts it from .vscode/mcp.json.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp.server.fastmcp import FastMCP  # noqa: E402

from leave_assistant.teams_tools import register  # noqa: E402

mcp = FastMCP("teams-assistant")
register(mcp)

if __name__ == "__main__":
    print("teams-assistant starting", file=sys.stderr)
    mcp.run()
