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

import requests

MAX_DAYS = 60
SHOW_AS = ("oof", "busy", "free", "tentative", "workingElsewhere")  # oof = Out of office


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
        try:
            r = requests.post(flow_url, json=_card(payload), timeout=30)
        except requests.RequestException as e:
            return {"status": "error", "error": f"Could not reach the flow: {e.__class__.__name__}"}
        if not r.ok:
            return {"status": "error", "error": f"The flow endpoint answered HTTP {r.status_code}.", "request": preview}
        mode, note = "sent_to_flow", f"Flow accepted the request (HTTP {r.status_code}). Confirmation arrives in Teams."
    else:
        (outbox / f"block_{fp}.json").write_text(json.dumps(payload, indent=1))
        if queued:
            mode, note = "queued_for_flow", ("Command file written to the synced folder. OneDrive uploads it and the flow "
                                             "runs within a minute or two; the result is posted to you in Teams.")
        else:
            mode, note = "dry_run", "No flow connected: request saved to the outbox folder only."
    sent[fp] = now
    log.write_text(json.dumps(sent, indent=1))
    return {"status": mode, "request": preview, "note": note}
