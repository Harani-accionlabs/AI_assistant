"""Business logic that joins the rules engine and the storage.

Read methods are safe to expose to an AI model. Write methods (record_applied, approve_*,
cancel, reject) are for the web page's buttons and the approval step, not for the model.
"""
import datetime

from . import policy as P
from .dates import DateError, parse_date


class LeaveService:
    def __init__(self, policy, store, today_fn=datetime.date.today):
        self.policy, self.store, self.today_fn = policy, store, today_fn

    # ---- helpers
    def _end_for_days(self, type_text, start, days):
        """The last day of a leave of `days` leave-days starting at `start` (weekends and holidays skipped
        for working-day leave types). Code does this, because a language model cannot be trusted to."""
        if days < 1 or days > 400:
            raise DateError("The number of days must be between 1 and 400.")
        key = P.resolve_type(type_text, self.policy)
        if key is None:
            return start                       # an unknown leave type is reported by the rules check
        cfg = self.policy["leave_types"][key]
        every_day = cfg.get("count") == "calendar" or cfg.get("restricted_holiday")
        counted, d = 0, start
        for _ in range(days * 10 + 400):
            if every_day or P.is_working_day(d, self.policy):
                counted += 1
                if counted == days:
                    return d
            d += datetime.timedelta(days=1)
        raise DateError("Could not find that many leave days. Check the weekend and holiday settings.")

    def _parse_range(self, type_text, start_text, end_text, days):
        today = self.today_fn()
        start = parse_date(start_text, today)
        try:
            value = float(days or 0)
            whole = value == int(value)
        except (TypeError, ValueError):
            raise DateError("The number of days must be a whole number.")
        if not whole:
            raise DateError("Part days are not supported yet. Please use whole days.")
        days, has_end = int(value), bool(str(end_text).strip())
        if days and has_end:
            raise DateError("Give either an end date or a number of days, not both.")
        if days:
            return start, self._end_for_days(type_text, start, days)
        return start, (parse_date(end_text, today) if has_end else start)

    def _check(self, user_id, type_text, start_text, end_text, days=0):
        start, end = self._parse_range(type_text, start_text, end_text, days)
        return P.validate(self.policy, self.store.get_join_date(user_id), self.store.list_leaves(user_id),
                          type_text, start, end, self.today_fn())

    # ---- read-only (safe for the model)
    def policy_summary(self):
        out = []
        for key, c in self.policy["leave_types"].items():
            rule = []
            if "annual_quota" in c:
                rule.append(f"{c['annual_quota']} days per leave year")
            if "accrual" in c:
                a = c["accrual"]
                rule.append(f"1 day earned per {a['per_working_days']} working days, up to {a['annual_cap']} per year")
            if "max_per_request" in c:
                rule.append(f"at most {c['max_per_request']['days']} day(s) per request")
            if c.get("count") == "calendar":
                rule.append("counts every calendar day")
            if c.get("needs_manager_approval"):
                rule.append("needs manager approval")
            if c.get("restricted_holiday"):
                rule.append("only on the restricted holiday dates")
            out.append({"leave_type": key, "name": c["name"], "code": c.get("code", ""),
                        "rules": "; ".join(rule) or "no yearly limit", "note": c.get("note", "")})
        return {"organization": self.policy["organization"], "leave_types": out,
                "upcoming_public_holidays": [f"{d:%a %d %b %Y}: {n}" for d, n in sorted(self.policy["holidays"].items())
                                             if d >= self.today_fn()][:6]}

    def balance(self, user_id):
        return P.balance_summary(self.policy, self.store.get_join_date(user_id),
                                 self.store.list_leaves(user_id), self.today_fn())

    def preview(self, user_id, type_text, start_text, end_text="", days=0):
        """Check a request. Saves nothing. Give an end date OR a number of days."""
        try:
            result = self._check(user_id, type_text, start_text, end_text, days)
        except DateError as e:
            return {"allowed": False, "reasons": [str(e)], "warnings": []}
        return result.to_dict()

    def list_leaves(self, user_id, status=""):
        rows = self.store.list_leaves(user_id, [status] if status else None)
        return [{"id": r["id"], "leave_type": r["leave_type"], "start_date": r["start_date"],
                 "end_date": r["end_date"], "status": r["status"], "reason": r["reason"] or ""} for r in rows]

    # ---- writes (not for the model)
    def record_applied(self, user_id, type_text, start_text, end_text="", reason="", days=0):
        """Save a leave the person has applied for in the company system. Checks the rules again."""
        try:
            result = self._check(user_id, type_text, start_text, end_text, days)
        except DateError as e:
            return {"saved": False, "reasons": [str(e)]}
        if not result.allowed:
            return {"saved": False, "reasons": result.reasons}
        leave_id = self.store.add_leave(user_id, result.leave_type, result.start, result.end,
                                        result.days_by_year, reason, "applied")
        return {"saved": True, "id": leave_id, "warnings": result.warnings, **result.to_dict()}

    def approve(self, user_id, leave_id):
        return self.store.set_status(user_id, leave_id, "approved")

    def reject(self, user_id, leave_id):
        return self.store.set_status(user_id, leave_id, "rejected")

    def cancel(self, user_id, leave_id):
        return self.store.set_status(user_id, leave_id, "cancelled")

    def approve_by_dates(self, user_id, type_text, start_iso, end_iso):
        """Used when an approval email arrives. The company's approval is the source of truth, so the
        balance is not checked again. Safe to call twice for the same email."""
        start, end = datetime.date.fromisoformat(start_iso), datetime.date.fromisoformat(end_iso)
        key = P.resolve_type(type_text, self.policy)
        if key is None:
            return {"ok": False, "message": f"Unknown leave type '{type_text}'."}
        for rec in self.store.list_leaves(user_id):
            if rec["start_date"] == start_iso and rec["end_date"] == end_iso and rec["status"] in P.ACTIVE:
                if rec["status"] == "applied":
                    self.store.set_status(user_id, rec["id"], "approved")
                    return {"ok": True, "id": rec["id"], "action": "marked approved"}
                return {"ok": True, "id": rec["id"], "action": "already approved"}
        cfg = self.policy["leave_types"][key]
        days = P.split_by_year(P.counted_days(start, end, cfg, self.policy), self.policy)
        leave_id = self.store.add_leave(user_id, key, start, end, {ys.isoformat(): n for ys, n in days.items()},
                                        "Created from the approval email", "approved", "approval_email")
        return {"ok": True, "id": leave_id, "action": "created as approved"}
