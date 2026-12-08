"""Read-only Outlook + Teams MCP server (stdio). Claude does the summarizing; this only fetches.

Never print() to stdout here: stdout is the MCP protocol channel.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from mcp.server.fastmcp import FastMCP

from graph import UNTRUSTED_NOTE, get, html_to_text, parse_ts, trim_reply_chain

mcp = FastMCP("m365")
TZ = os.environ.get("M365_TIMEZONE", "India Standard Time")
_ME = {}


def _me_id() -> str:
    if "id" not in _ME:
        _ME["id"] = get("/me", {"$select": "id"})["id"]
    return _ME["id"]


@mcp.tool()
def list_unread_emails(limit: int = 10) -> str:
    """List unread emails in the Inbox, newest first (sender, subject, time, preview, id)."""
    limit = max(1, min(limit, 25))
    data = get(
        "/me/mailFolders/inbox/messages",
        {
            # receivedDateTime must lead the filter when it is also in $orderby
            "$filter": "receivedDateTime ge 1900-01-01T00:00:00Z and isRead eq false",
            "$orderby": "receivedDateTime desc",
            "$top": str(limit),
            "$select": "id,subject,from,receivedDateTime,bodyPreview",
        },
    )
    rows = data.get("value", [])
    if not rows:
        return "No unread emails."
    out = [UNTRUSTED_NOTE]
    for m in rows:
        sender = (m.get("from") or {}).get("emailAddress", {})
        out.append(
            f"- id={m['id']}\n  from: {sender.get('name')} <{sender.get('address')}>\n"
            f"  received: {m['receivedDateTime']}\n  subject: {m.get('subject')}\n"
            f"  preview: {m.get('bodyPreview', '')[:200]}"
        )
    return "\n".join(out)


@mcp.tool()
def get_email(message_id: str) -> str:
    """Read one email's full text (reply chain trimmed, length capped). Use an id from list_unread_emails."""
    m = get(
        f"/me/messages/{message_id}",
        {"$select": "subject,from,toRecipients,receivedDateTime,body"},
        headers={"Prefer": 'outlook.body-content-type="text"'},
    )
    sender = (m.get("from") or {}).get("emailAddress", {})
    body = trim_reply_chain(m["body"]["content"])
    return (
        f"{UNTRUSTED_NOTE}\nFrom: {sender.get('name')} <{sender.get('address')}>\n"
        f"Received: {m['receivedDateTime']}\nSubject: {m.get('subject')}\n\n{body}"
    )


@mcp.tool()
def search_emails(query: str, limit: int = 10) -> str:
    """Search the mailbox (sender, subject, body) and list matches."""
    data = get(
        "/me/messages",
        {"$search": f'"{query}"', "$top": str(max(1, min(limit, 25))),
         "$select": "id,subject,from,receivedDateTime,isRead,bodyPreview"},
    )
    rows = data.get("value", [])
    if not rows:
        return "No matches."
    out = [UNTRUSTED_NOTE]
    for m in rows:
        sender = (m.get("from") or {}).get("emailAddress", {})
        out.append(
            f"- id={m['id']} unread={not m.get('isRead')} from={sender.get('address')} "
            f"at={m['receivedDateTime']}\n  subject: {m.get('subject')}\n"
            f"  preview: {m.get('bodyPreview', '')[:160]}"
        )
    return "\n".join(out)


@mcp.tool()
def list_unread_chats(limit: int = 10) -> str:
    """List Teams chats whose latest message is newer than your last-read marker and not sent by you."""
    me = _me_id()
    data = get(
        "/me/chats",
        {"$expand": "lastMessagePreview",
         "$orderby": "lastMessagePreview/createdDateTime desc", "$top": "50"},
    )
    out = []
    for c in data.get("value", []):
        lm = c.get("lastMessagePreview")
        if not lm or lm.get("messageType") != "message":
            continue
        user = (lm.get("from") or {}).get("user") or {}
        if user.get("id") == me:
            continue
        read = (c.get("viewpoint") or {}).get("lastMessageReadDateTime")
        if read and parse_ts(lm["createdDateTime"]) <= parse_ts(read):
            continue
        text = html_to_text((lm.get("body") or {}).get("content", ""))[:200]
        out.append(
            f"- chat_id={c['id']}\n  chat: {c.get('topic') or c.get('chatType')}\n"
            f"  last from: {user.get('displayName', 'unknown')} at {lm['createdDateTime']}\n"
            f"  preview: {text}"
        )
        if len(out) >= max(1, min(limit, 25)):
            break
    return "No unread chats." if not out else "\n".join([UNTRUSTED_NOTE] + out)


@mcp.tool()
def get_chat_messages(chat_id: str, limit: int = 20) -> str:
    """Read the most recent messages in one Teams chat (oldest first). Use a chat_id from list_unread_chats."""
    data = get(f"/me/chats/{chat_id}/messages", {"$top": str(max(1, min(limit, 50)))})
    msgs = [m for m in data.get("value", []) if m.get("messageType") == "message"]
    out = [UNTRUSTED_NOTE]
    for m in reversed(msgs):
        who = ((m.get("from") or {}).get("user") or {}).get("displayName", "unknown")
        text = html_to_text((m.get("body") or {}).get("content", ""))[:1500]
        out.append(f"[{m['createdDateTime']}] {who}: {text}")
    return "\n".join(out)


@mcp.tool()
def list_calendar_events(days: int = 7) -> str:
    """List calendar events from now through the next N days (including your own blocks)."""
    start = datetime.now(timezone.utc)
    end = start + timedelta(days=max(1, min(days, 60)))
    data = get(
        "/me/calendarView",
        {"startDateTime": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
         "endDateTime": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
         "$orderby": "start/dateTime", "$top": "50",
         "$select": "subject,start,end,isAllDay,showAs,location"},
        headers={"Prefer": f'outlook.timezone="{TZ}"'},
    )
    rows = data.get("value", [])
    if not rows:
        return "No events in that range."
    return "\n".join(
        f"- {e['start']['dateTime'][:16]} to {e['end']['dateTime'][:16]} ({TZ}) "
        f"{'[all day] ' if e.get('isAllDay') else ''}{e.get('subject')} "
        f"[{e.get('showAs')}]" for e in rows
    )


@mcp.tool()
def unread_digest(max_emails: int = 8, max_chats: int = 8) -> str:
    """FASTEST way to summarize everything unread: returns unread emails (with trimmed bodies) AND unread
    Teams chats (with their recent messages) in ONE call. Prefer this over calling the list/get tools one by one."""
    max_emails = max(1, min(max_emails, 15))
    max_chats = max(1, min(max_chats, 10))
    with ThreadPoolExecutor(max_workers=8) as pool:
        mails_f = pool.submit(
            get, "/me/mailFolders/inbox/messages",
            {"$filter": "receivedDateTime ge 1900-01-01T00:00:00Z and isRead eq false",
             "$orderby": "receivedDateTime desc", "$top": str(max_emails),
             "$select": "id,subject,from,receivedDateTime,body"},
            {"Prefer": 'outlook.body-content-type="text"'},
        )
        chats_f = pool.submit(_unread_chat_ids, max_chats)
        mails = mails_f.result().get("value", [])
        chat_ids = chats_f.result()
        msgs_f = [pool.submit(get, f"/me/chats/{cid}/messages", {"$top": "5"}) for cid, _ in chat_ids]
        out = [UNTRUSTED_NOTE, "== UNREAD EMAILS =="]
        if not mails:
            out.append("None.")
        for m in mails:
            sender = (m.get("from") or {}).get("emailAddress", {})
            body = trim_reply_chain(m["body"]["content"], cap=1200)
            out.append(f"- from {sender.get('name')} <{sender.get('address')}> at {m['receivedDateTime']}\n"
                       f"  subject: {m.get('subject')}\n  {body}")
        out.append("== UNREAD TEAMS CHATS ==")
        if not chat_ids:
            out.append("None.")
        for (cid, title), fut in zip(chat_ids, msgs_f):
            out.append(f"- chat: {title}")
            rows = [x for x in fut.result().get("value", []) if x.get("messageType") == "message"]
            for x in reversed(rows):
                who = ((x.get("from") or {}).get("user") or {}).get("displayName", "unknown")
                out.append(f"  [{x['createdDateTime']}] {who}: {html_to_text((x.get('body') or {}).get('content', ''))[:500]}")
    return "\n".join(out)


def _unread_chat_ids(limit: int):
    me = _me_id()
    data = get("/me/chats", {"$expand": "lastMessagePreview",
                             "$orderby": "lastMessagePreview/createdDateTime desc", "$top": "30"})
    res = []
    for c in data.get("value", []):
        lm = c.get("lastMessagePreview")
        if not lm or lm.get("messageType") != "message":
            continue
        if ((lm.get("from") or {}).get("user") or {}).get("id") == me:
            continue
        read = (c.get("viewpoint") or {}).get("lastMessageReadDateTime")
        if read and parse_ts(lm["createdDateTime"]) <= parse_ts(read):
            continue
        res.append((c["id"], c.get("topic") or c.get("chatType")))
        if len(res) >= limit:
            break
    return res


if __name__ == "__main__":
    mcp.run()  # stdio
