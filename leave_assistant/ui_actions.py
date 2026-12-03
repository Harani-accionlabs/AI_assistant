"""What the Leave panel's buttons do. No web library here, so it can be tested.

These are the WRITE steps. They are only ever called by a person clicking a button, never by the AI model.
"""


def type_choices(svc):
    return [(f"{c['name']} ({c.get('code', key)})", key) for key, c in svc.policy["leave_types"].items()]


def _type_name(svc, key):
    cfg = svc.policy["leave_types"].get(key)
    return cfg["name"] if cfg else key


def format_result(result):
    if not result.get("allowed"):
        return "**❌ Not allowed**\n\n" + "\n".join(f"- {r}" for r in result.get("reasons", []))
    out = [f"**✅ Allowed:** {result['leave_type_name']}",
           f"- Dates: **{result['start_date']} to {result['end_date']}**",
           f"- Working days counted: **{result['working_days']}**"]
    for b in result.get("balances", []):
        if b["remaining_after"] is not None:
            out.append(f"- {b['year']}: {b['already_used_or_pending']} used or pending, "
                       f"**{b['remaining_after']} left** after this leave")
    out += [f"- ℹ️ {w}" for w in result.get("warnings", [])]
    return "\n".join(out)


def preview(svc, user, type_key, start, end):
    if not type_key or not str(start).strip():
        return "Choose a leave type and a start date."
    return format_result(svc.preview(user, type_key, start, end or ""))


def record_applied(svc, user, type_key, start, end, reason):
    if not type_key or not str(start).strip():
        return "Choose a leave type and a start date."
    out = svc.record_applied(user, type_key, start, end or "", (reason or "").strip())
    if not out.get("saved"):
        return "**❌ Not saved**\n\n" + "\n".join(f"- {r}" for r in out.get("reasons", []))
    text = (f"**✅ Saved** as leave `{out['id']}` (status: applied), {out['start_date']} to {out['end_date']}, "
            f"{out['working_days']} working day(s).\n\nWhen your manager approves, mark it approved below.")
    return text + "".join(f"\n- ℹ️ {w}" for w in out.get("warnings", []))


def change_status(svc, user, leave_id, action):
    verbs = {"approve": "approved", "reject": "rejected", "cancel": "cancelled"}
    if action not in verbs:
        return "Unknown action."
    if not leave_id:
        return "Select a leave first."
    ok, msg = getattr(svc, action)(user, leave_id)
    return f"**✅ Done:** leave `{leave_id}` is now {verbs[action]}." if ok else f"**❌ {msg}**"


def balance_rows(svc, user):
    rows = []
    for b in svc.balance(user):
        rows.append([f"{b['name']} ({b['code']})", b["year"],
                     "-" if b["entitlement"] is None else b["entitlement"], b["used"], b["pending_approval"],
                     "-" if b["remaining"] is None else b["remaining"]])
    return rows


def leave_rows(svc, user):
    return [[r["id"], _type_name(svc, r["leave_type"]), r["start_date"], r["end_date"], r["status"], r["reason"]]
            for r in svc.list_leaves(user)]


def leave_choices(svc, user):
    """Leaves that can still be changed, as (label, id)."""
    return [(f"{r['start_date']} to {r['end_date']} · {_type_name(svc, r['leave_type'])} · {r['status']} · {r['id']}", r["id"])
            for r in svc.list_leaves(user) if r["status"] in ("applied", "approved")]
