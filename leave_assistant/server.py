"""The MCP server. Only READ tools are exposed: the model can look things up and preview a leave,
but it can never save, approve or cancel one.

Run locally (one user):       python -m leave_assistant.server
Run as a shared HTTP server:  MCP_TRANSPORT=streamable-http python -m leave_assistant.server
    Do NOT expose the HTTP server to other people until sign-in is added (see current_user()).
"""
if not __package__:
    raise SystemExit("This file is part of a package and cannot be run directly. "
                     "From the project folder run:  python -m leave_assistant.server")

import datetime
import json
import os

from mcp.server.fastmcp import FastMCP

from .bootstrap import default_user, make_service

mcp = FastMCP("leave-assistant",
              host=os.environ.get("MCP_HOST", "127.0.0.1"),
              port=int(os.environ.get("MCP_PORT", "8000")))

_service = None


def service():
    """Built on first use, from the policy file and the database path in the settings."""
    global _service
    if _service is None:
        _service = make_service()
    return _service


def current_user():
    """WHO is asking. This must never come from a tool argument, because the model could be
    tricked into asking about someone else. For now it is one fixed user from the environment.
    For a shared server, replace this with the signed-in user from the validated login token."""
    return default_user()


def _json(data):
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


@mcp.tool()
def get_today() -> str:
    """Today's date and weekday. Use this instead of guessing the date."""
    today = datetime.date.today()
    return f"{today:%A, %d %B %Y} ({today.isoformat()})"


@mcp.tool()
def get_leave_policy() -> str:
    """Show the company's leave types, their rules (yearly quota, earning, limits) and upcoming holidays."""
    return _json(service().policy_summary())


@mcp.tool()
def get_my_balance() -> str:
    """Show the signed-in person's leave balance for the current leave year, per leave type:
    entitlement, days used, days waiting for approval, and days remaining."""
    return _json(service().balance(current_user()))


@mcp.tool()
def preview_leave(leave_type: str, start_date: str, end_date: str = "", days: int = 0) -> str:
    """Check whether a leave request is allowed under the company policy. Saves NOTHING.
    Pass the dates exactly as the user wrote them (for example 'next Friday' or '15 December');
    the server works out the real dates, so never convert or calculate them yourself.
    If the user gives a number of days (for example '5 days starting next Monday'), pass days=5 and leave
    end_date empty: the server finds the last day, skipping weekends and holidays. Never work out the end date yourself.
    Returns the exact dates, working days counted, balance after, and the reasons if it is not allowed.
    If it is allowed, tell the user to apply in the company system and save it in the Leave tab."""
    return _json(service().preview(current_user(), leave_type, start_date, end_date, days))


@mcp.tool()
def list_my_leaves(status: str = "") -> str:
    """List the signed-in person's saved leaves. status can be applied, approved, rejected or cancelled
    (empty means all)."""
    return _json(service().list_leaves(current_user(), status))


def main():
    transport = os.environ.get("MCP_TRANSPORT", "stdio")
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
