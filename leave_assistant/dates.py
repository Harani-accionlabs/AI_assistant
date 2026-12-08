"""The leave rules engine. Pure functions: no files, no database, no clock.

Everything the model must never guess (working days, balances, caps, overlaps)
is decided here, from the policy file and the user's existing leave records.
"""
import datetime
import re
from dataclasses import dataclass, field

import yaml


class PolicyError(ValueError):
    """The policy file is missing something or contains a mistake."""


ACTIVE = ("applied", "approved")          # statuses that use up balance and block dates


# ----------------------------------------------------------------------------- loading
def norm(text):
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def _as_date(value):
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value))
    except ValueError:
        raise PolicyError(f"'{value}' is not a valid date. Write dates like 2026-12-25.")


def load_policy(path):
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return build_policy(raw)


def build_policy(raw):
    problems = []
    if not isinstance(raw, dict):
        raise PolicyError("The policy file is empty or not a YAML mapping.")
    types = raw.get("leave_types")
    if not isinstance(types, dict) or not types:
        raise PolicyError("The policy needs a 'leave_types' section with at least one leave type.")

    start = raw.get("leave_year_start") or {"month": 1, "day": 1}
    try:
        datetime.date(2001, int(start["month"]), int(start["day"]))
    except (KeyError, ValueError, TypeError):
        problems.append("leave_year_start needs a real month and day, e.g. { month: 4, day: 1 }.")
        start = {"month": 1, "day": 1}

    weekend = raw.get("weekend", [5, 6])
    if not (isinstance(weekend, list) and all(isinstance(x, int) and 0 <= x <= 6 for x in weekend)):
        problems.append("weekend must be a list of numbers from 0 (Monday) to 6 (Sunday).")
        weekend = [5, 6]

    policy = {
        "organization": raw.get("organization", ""),
        "timezone": raw.get("timezone", "UTC"),
        "leave_year_start": (int(start["month"]), int(start["day"])),
        "weekend": set(weekend),
        "backdate_days": int(raw.get("backdate_days", 0)),
        "notice_days": int(raw.get("notice_days", 0)),
        "holidays": {_as_date(k): str(v) for k, v in (raw.get("holidays") or {}).items()},
        "restricted_holidays": {_as_date(k): str(v) for k, v in (raw.get("restricted_holidays") or {}).items()},
        "leave_types": {}, "alias_map": {},
    }

    for key, cfg in types.items():
        cfg = dict(cfg or {})
        if not cfg.get("name"):
            problems.append(f"Leave type '{key}' needs a name.")
            continue
        for field_name in ("max_per_request",):
            if field_name in cfg and not (isinstance(cfg[field_name], dict) and "days" in cfg[field_name]):
                problems.append(f"{key}: {field_name} must look like {{ days: 3 }}.")
        if "accrual" in cfg:
            a = cfg["accrual"]
            if not (isinstance(a, dict) and a.get("per_working_days", 0) > 0 and a.get("annual_cap", 0) > 0):
                problems.append(f"{key}: accrual needs per_working_days and annual_cap, e.g. "
                                "{ per_working_days: 20, annual_cap: 12 }.")
        if cfg.get("count", "working") not in ("working", "calendar"):
            problems.append(f"{key}: count must be 'working' or 'calendar'.")
        if "annual_quota" in cfg and "accrual" in cfg:
            problems.append(f"{key}: use either annual_quota or accrual, not both.")
        cfg["key"] = key
        policy["leave_types"][key] = cfg
        names = [key, cfg["name"], cfg.get("code", "")] + list(cfg.get("aliases") or [])
        for n in names:
            n = norm(n)
            if not n:
                continue
            if n in policy["alias_map"] and policy["alias_map"][n] != key:
                problems.append(f"The name '{n}' is used for both '{policy['alias_map'][n]}' and '{key}'.")
            policy["alias_map"][n] = key
    if problems:
        raise PolicyError("Problems in the policy file:\n- " + "\n- ".join(problems))
    return policy


# ----------------------------------------------------------------------------- dates
def resolve_type(raw, policy):
    """Find the leave type from a name, code or alias. Understands 'Casual leave/Wellness leaves (CL/WL)'."""
    candidates = [norm(raw)]
    m = re.search(r"\(([^)]+)\)", str(raw))
    if m:
        candidates.append(norm(m.group(1)))
    for c in candidates:
        if c in policy["alias_map"]:
            return policy["alias_map"][c]
    return None


def daterange(start, end):
    d = start
    while d <= end:
        yield d
        d += datetime.timedelta(days=1)


def is_working_day(d, policy):
    return d.weekday() not in policy["weekend"] and d not in policy["holidays"]


def counted_days(start, end, cfg, policy):
    days = list(daterange(start, end))
    if cfg.get("restricted_holiday") or cfg.get("count") == "calendar":
        return days
    return [d for d in days if is_working_day(d, policy)]


def year_start(d, policy):
    m, day = policy["leave_year_start"]
    candidate = datetime.date(d.year, m, day)
    return candidate if d >= candidate else datetime.date(d.year - 1, m, day)


def year_label(ys, policy):
    return str(ys.year) if policy["leave_year_start"] == (1, 1) else f"{ys.year}-{str(ys.year + 1)[2:]}"


def split_by_year(days, policy):
    out = {}
    for d in days:
        ys = year_start(d, policy)
        out[ys] = out.get(ys, 0) + 1
    return out


# ----------------------------------------------------------------------------- balances
def accrued_days(cfg, join_date, as_of, policy):
    """Days earned so far in the leave year containing as_of."""
    acc = cfg["accrual"]
    ys = year_start(as_of, policy)
    if join_date and join_date > as_of:
        return 0
    begin = max(ys, join_date) if join_date else ys
    worked = sum(1 for d in daterange(begin, as_of) if is_working_day(d, policy))
    return min(acc["annual_cap"], worked // acc["per_working_days"])


def entitlement(cfg, ys, join_date, today, policy):
    """Days available in the leave year starting at ys. None means no yearly limit is tracked."""
    if "annual_quota" in cfg:
        return cfg["annual_quota"]
    if "accrual" in cfg:
        next_ys = datetime.date(ys.year + 1, *policy["leave_year_start"])
        as_of = min(today, next_ys - datetime.timedelta(days=1))
        return 0 if as_of < ys else accrued_days(cfg, join_date, as_of, policy)
    return None


def used_days(records, leave_type, ys, statuses=ACTIVE):
    return sum(r["days_by_year"].get(ys.isoformat(), 0)
               for r in records if r["leave_type"] == leave_type and r["status"] in statuses)


def balance_summary(policy, join_date, records, today):
    ys = year_start(today, policy)
    rows = []
    for key, cfg in policy["leave_types"].items():
        ent = entitlement(cfg, ys, join_date, today, policy)
        used = used_days(records, key, ys, ("approved",))
        pending = used_days(records, key, ys, ("applied",))
        row = {"leave_type": key, "name": cfg["name"], "code": cfg.get("code", ""),
               "year": year_label(ys, policy), "entitlement": ent, "used": used, "pending_approval": pending,
               "remaining": None if ent is None else max(0, ent - used - pending)}
        if "accrual" in cfg:
            row["annual_cap"] = cfg["accrual"]["annual_cap"]
            row["earned_so_far"] = ent
            if join_date is None:
                row["warning"] = "Joining date is not set, so earning is counted from the start of the leave year."
        if cfg.get("note"):
            row["note"] = cfg["note"]
        rows.append(row)
    return rows


# ----------------------------------------------------------------------------- validation
@dataclass
class Result:
    allowed: bool = False
    leave_type: str = ""
    leave_type_name: str = ""
    start: datetime.date = None
    end: datetime.date = None
    counted_days: list = field(default_factory=list)
    days_by_year: dict = field(default_factory=dict)      # {"2026-01-01": 2}
    balances: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def to_dict(self):
        return {
            "allowed": self.allowed, "reasons": self.reasons, "warnings": self.warnings,
            "leave_type": self.leave_type, "leave_type_name": self.leave_type_name,
            "start_date": self.start.isoformat() if self.start else None,
            "end_date": self.end.isoformat() if self.end else None,
            "working_days": len(self.counted_days), "balances": self.balances,
        }


def validate(policy, join_date, records, type_raw, start, end, today):
    """Check a request. records are this user's leave records (dicts), any status."""
    r = Result(start=start, end=end)
    key = resolve_type(type_raw, policy)
    if key is None:
        names = ", ".join(f"{c['name']} ({c.get('code', key)})" for key, c in policy["leave_types"].items())
        r.reasons.append(f"Unknown leave type '{type_raw}'. Available types: {names}.")
        return r
    cfg = policy["leave_types"][key]
    r.leave_type, r.leave_type_name = key, cfg["name"]
    if end < start:
        r.reasons.append("The end date is before the start date.")
        return r

    days = counted_days(start, end, cfg, policy)
    r.counted_days = days
    r.days_by_year = {ys.isoformat(): n for ys, n in split_by_year(days, policy).items()}

    if cfg.get("restricted_holiday"):
        bad = [d for d in daterange(start, end) if d not in policy["restricted_holidays"]]
        if bad:
            listed = ", ".join(f"{d:%d %b %Y} ({n})" for d, n in sorted(policy["restricted_holidays"].items()))
            r.reasons.append(f"Restricted holiday leave is only for the listed dates: {listed or 'none set'}.")
    elif not days:
        r.reasons.append("These dates fall only on weekends or holidays, so no leave is needed.")

    backdate = cfg.get("backdate_days", policy["backdate_days"])
    if start < today and (today - start).days > backdate:
        r.reasons.append("The start date is in the past." if backdate == 0 else
                         f"{cfg['name']} can be applied at most {backdate} day(s) after the fact.")
    notice = cfg.get("notice_days", policy["notice_days"])
    if start >= today and (start - today).days < notice:
        r.reasons.append(f"{cfg['name']} needs {notice} day(s) notice; this starts in {(start - today).days}.")

    cap = cfg.get("max_per_request")
    if cap and len(days) > cap["days"]:
        r.reasons.append(f"{cfg['name']} allows at most {cap['days']} day(s) per request; this request has {len(days)}.")

    for rec in records:
        if rec["status"] in ACTIVE and datetime.date.fromisoformat(rec["start_date"]) <= end \
                and datetime.date.fromisoformat(rec["end_date"]) >= start:
            r.reasons.append(f"This overlaps your {rec['status']} leave from {rec['start_date']} to {rec['end_date']}.")

    for ys, n in sorted(split_by_year(days, policy).items()):
        ent = entitlement(cfg, ys, join_date, today, policy)
        used = used_days(records, key, ys)
        bal = {"year": year_label(ys, policy), "entitlement": ent, "already_used_or_pending": used,
               "requested": n, "remaining_after": None if ent is None else ent - used - n}
        r.balances.append(bal)
        if ent is not None and n > ent - used:
            word = "earned so far" if "accrual" in cfg else "in the yearly quota"
            r.reasons.append(f"Not enough {cfg['name']} for {bal['year']}: {max(0, ent - used)} day(s) "
                             f"available ({word}), {n} requested.")

    skipped = [f"{d:%d %b} ({policy['holidays'][d]})" for d in daterange(start, end)
               if d in policy["holidays"] and not cfg.get("restricted_holiday")]
    if skipped:
        r.warnings.append("Public holidays are not counted: " + ", ".join(skipped) + ".")
    if "accrual" in cfg and join_date is None:
        r.warnings.append("Your joining date is not set, so earning is counted from the start of the leave year.")
    if cfg.get("needs_manager_approval"):
        r.warnings.append("This leave needs your manager's approval.")
    if cfg.get("note"):
        r.warnings.append(cfg["note"])

    r.allowed = not r.reasons
    return r
