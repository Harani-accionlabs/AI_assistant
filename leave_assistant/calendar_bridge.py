"""Sends 'block my calendar' requests to the Power Automate flow, with guard rails.

Guard rails (the server enforces them, not the LLM):
  - dates are validated (ISO, end >= start, at most MAX_DAYS long); show_as is one of SHOW_AS
  - nothing is sent until the caller passes confirm=True (preview first)
  - the same request is never sent twice (fingerprint log)
  - webhook URL configured -> POSTed to the flow's Teams webhook trigger
  - otherwise the request is written as a JSON file into the outbox folder. When that folder is a synced
    OneDrive folder, a flow with the trigger "When a file is created" picks it up (no HTTP, no premium).
  - the "already sent" log lives in log_path, never in the synced folder
"""
import datetime
import hashlib
import json
import pathlib

import urllib.error
import urllib.request

MAX_DAYS = 60
SHOW_AS = ("oof", "busy", "free", "tentative", "workingElsewhere")  # oof = Out of office


def _post(url, payload):
    """POST JSON with the standard library. Returns (http_status, error_text)."""
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, None
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, OSError) as e:
        return None, e.__class__.__name__


_BUSY = {"oof": "OOF", "busy": "BUSY", "free": "FREE", "tentative": "TENTATIVE", "workingElsewhere": "WORKINGELSEWHERE"}


def _ics(payload, d1, d2):
    """An all-day calendar file. Double-click it and Outlook adds the event: no flow, no account setup."""
    nxt = d2 + datetime.timedelta(days=1)  # all-day events end on the following day
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//teams-assistant//EN", "BEGIN:VEVENT",
             f"UID:{payload['request_id']}@teams-assistant", f"DTSTAMP:{stamp}",
             f"DTSTART;VALUE=DATE:{d1:%Y%m%d}", f"DTEND;VALUE=DATE:{nxt:%Y%m%d}",
             f"SUMMARY:{payload['label']}", f"TRANSP:{'TRANSPARENT' if payload['show_as'] == 'free' else 'OPAQUE'}",
             f"X-MICROSOFT-CDO-BUSYSTATUS:{_BUSY[payload['show_as']]}", "END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


def _card(payload):
    return {"type": "message", "attachments": [{
        "contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None,
        "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
                    "version": "1.2", "body": [{"type": "TextBlock", "text": json.dumps(payload)}]}}]}


def request_block(start, end, label, confirm, flow_url, outbox, show_as="oof", now=None, queued=False, log_path=None):
    try:
        d1, d2 = datetime.date.fromisoformat(str(start)), datetime.date.fromisoformat(str(end))
    except ValueError:
        return {"status": "error", "error": "Dates must be YYYY-MM-DD."}
    if d2 < d1:
        return {"status": "error", "error": "end_date is before start_date."}
    if show_as not in SHOW_AS:
        return {"status": "error", "error": f"show_as must be one of: {', '.join(SHOW_AS)}."}
    days = (d2 - d1).days + 1
    if days > MAX_DAYS:
        return {"status": "error", "error": f"That is {days} days; the limit is {MAX_DAYS}."}
    label = " ".join(str(label or "Leave").split())[:60] or "Leave"
    fp = hashlib.sha1(f"{d1}|{d2}|{label.lower()}|{show_as}".encode()).hexdigest()[:10]
    outbox = pathlib.Path(outbox)
    log = pathlib.Path(log_path) if log_path else outbox / "sent.json"
    log.parent.mkdir(parents=True, exist_ok=True)
    sent = json.loads(log.read_text()) if log.exists() else {}
    preview = {"start": d1.isoformat(), "end": d2.isoformat(), "days": days, "label": label, "show_as": show_as, "request_id": fp}
    if fp in sent:
        return {"status": "already_sent", "request": preview, "sent_at": sent[fp]}
    if not confirm:
        return {"status": "needs_confirmation", "request": preview,
                "next_step": "Show this to the user. Only after they agree, call again with confirm=true."}
    now = (now or datetime.datetime.now(datetime.timezone.utc)).isoformat()
    payload = {"action": "block_calendar", **preview, "requested_at": now}
    outbox.mkdir(parents=True, exist_ok=True)
    if flow_url:
        status, err = _post(flow_url, _card(payload))
        if err:
            return {"status": "error", "error": f"Could not reach the flow: {err}"}
        if status is None or not 200 <= status < 300:
            return {"status": "error", "error": f"The flow endpoint answered HTTP {status}.", "request": preview}
        mode, note = "sent_to_flow", f"Flow accepted the request (HTTP {status}). Confirmation arrives in Teams."
    else:
        (outbox / f"block_{fp}.json").write_text(json.dumps(payload, indent=1))
        if queued:
            mode, note = "queued_for_flow", ("Command file written to the synced folder. OneDrive uploads it and the flow "
                                             "runs within a minute or two; the result is posted to you in Teams.")
        else:
            with open(outbox / f"block_{fp}.ics", "w", newline="", encoding="utf-8") as fh:
                fh.write(_ics(payload, d1, d2))
            mode, note = "dry_run", (f"No flow connected. Saved block_{fp}.ics in the outbox folder: double-click it "
                                     "to add the event to Outlook.")
    sent[fp] = now
    log.write_text(json.dumps(sent, indent=1))
    return {"status": mode, "request": preview, "note": note}