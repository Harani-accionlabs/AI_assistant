"""Company leave policy: loads config/policy.yaml and answers questions about its rules.

This file only READS the policy. It never saves anything. Every rule lives in the YAML file,
so changing a quota or a holiday needs no code change (restart the server afterwards).
"""
import collections
import dataclasses
import datetime
import pathlib
import re
from typing import Optional

import yaml


class PolicyError(ValueError):
    """The policy file is missing or has a mistake. The message says what to fix."""


def _to_date(value, where):
    # PyYAML turns an unquoted 2026-01-01 into a date already; quoted ones stay text.
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value))
    except ValueError:
        raise PolicyError(f"{where}: '{value}' is not a date. Use YYYY-MM-DD.") from None


def _norm(text):
    return re.sub(r"\s+", " ", str(text).strip().lower())


@dataclasses.dataclass(frozen=True)
class LeaveType:
    key: str                                  # the name used in the YAML, e.g. "privilege"
    name: str                                 # "Privilege Leave"
    code: str                                 # "PL"
    aliases: tuple = ()
    annual_quota: Optional[int] = None        # fixed days per leave year
    accrual_per_working_days: Optional[int] = None   # earn 1 day per N working days worked
    accrual_annual_cap: Optional[int] = None
    count: str = "working"                    # "working" or "calendar"
    max_days: Optional[int] = None            # longest single request
    notice_days: Optional[int] = None         # overrides the company-wide notice
    needs_manager_approval: bool = False
    restricted_holiday: bool = False          # only dates listed under restricted_holidays
    note: str = ""

    @property
    def is_accrual(self):
        return self.accrual_per_working_days is not None

    @property
    def is_unlimited(self):
        return self.annual_quota is None and not self.is_accrual


class Policy:
    def __init__(self, organization, timezone, year_start, weekend, backdate_days, notice_days,
                 holidays, restricted_holidays, leave_types):
        self.organization = organization
        self.timezone = timezone
        self.year_start = year_start              # (month, day)
        self.weekend = frozenset(weekend)         # 0 = Monday ... 6 = Sunday (date.weekday())
        self.backdate_days = backdate_days
        self.notice_days = notice_days
        self.holidays = holidays                  # {date: name}
        self.restricted_holidays = restricted_holidays
        self.leave_types = leave_types            # {key: LeaveType}

    # ---- leave year
    def leave_year_of(self, d):
        """The leave year a date belongs to, labelled by the calendar year it STARTS in."""
        month, day = self.year_start
        return d.year if (d.month, d.day) >= (month, day) else d.year - 1

    def leave_year_bounds(self, year):
        month, day = self.year_start
        start = datetime.date(year, month, day)
        return start, datetime.date(year + 1, month, day) - datetime.timedelta(days=1)

    # ---- calendar
    def is_working_day(self, d):
        return d.weekday() not in self.weekend and d not in self.holidays

    def working_days_between(self, start, end):
        """Working days from start to end, both included."""
        n, d = 0, start
        while d <= end:
            n += self.is_working_day(d)
            d += datetime.timedelta(days=1)
        return n

    def upcoming_holidays(self, from_date=None, limit=10):
        from_date = from_date or datetime.date.today()
        rows = sorted((d, n) for d, n in self.holidays.items() if d >= from_date)
        return rows[:limit]

    # ---- leave types
    def find_leave_type(self, text):
        """Match what the user typed (key, name, code or alias) to a leave type, or None."""
        wanted = _norm(text)
        if not wanted:
            return None
        for lt in self.leave_types.values():
            names = {_norm(lt.key), _norm(lt.name), _norm(lt.code), *map(_norm, lt.aliases)}
            if wanted in names:
                return lt
        # Fall back to a match only if exactly one leave type fits.
        hits = [lt for lt in self.leave_types.values()
                if wanted in _norm(lt.name) or any(wanted == _norm(a) for a in lt.aliases)]
        return hits[0] if len(hits) == 1 else None

    # ---- counting days
    def counted_dates(self, lt, start, end):
        """The dates in start..end that use up this leave type's days."""
        out, d = [], start
        while d <= end:
            if lt.restricted_holiday:
                counts = d in self.restricted_holidays
            elif lt.count == "calendar":
                counts = True
            else:
                counts = self.is_working_day(d)
            if counts:
                out.append(d)
            d += datetime.timedelta(days=1)
        return out

    def days_by_year(self, lt, start, end):
        """{leave year: days counted}. A leave over a year end is split between the two years."""
        tally = collections.Counter(self.leave_year_of(d) for d in self.counted_dates(lt, start, end))
        return dict(sorted(tally.items()))

    # ---- entitlement
    def earned_days(self, lt, join_date, as_of):
        """For accrual leave: days earned so far this leave year (1 per N working days worked, capped).
        Returns None if the joining date is not known."""
        if not lt.is_accrual or join_date is None:
            return None
        start, _ = self.leave_year_bounds(self.leave_year_of(as_of))
        begin = max(start, join_date)
        if begin > as_of:
            return 0
        worked = self.working_days_between(begin, as_of)
        earned = worked // lt.accrual_per_working_days
        return min(earned, lt.accrual_annual_cap) if lt.accrual_annual_cap is not None else earned

    def entitlement(self, lt, join_date, as_of):
        """Days available to take this leave year: a fixed quota, days earned so far, or None (no limit)."""
        if lt.annual_quota is not None:
            return lt.annual_quota
        return self.earned_days(lt, join_date, as_of)

    def notice_required(self, lt):
        return lt.notice_days if lt.notice_days is not None else self.notice_days

    # ---- for the "show me the policy" tool
    def summary(self, today=None):
        today = today or datetime.date.today()
        types = []
        for lt in self.leave_types.values():
            rules = []
            if lt.annual_quota is not None:
                rules.append(f"{lt.annual_quota} days per leave year")
            if lt.is_accrual:
                text = f"1 day earned per {lt.accrual_per_working_days} working days worked"
                if lt.accrual_annual_cap is not None:
                    text += f", at most {lt.accrual_annual_cap} days per leave year"
                rules.append(text)
            if lt.max_days is not None:
                rules.append(f"at most {lt.max_days} days in one request")
            if lt.count == "calendar":
                rules.append("counts every calendar day, not only working days")
            if lt.restricted_holiday:
                rules.append("only on the restricted-holiday dates")
            if lt.needs_manager_approval:
                rules.append("needs manager approval")
            if self.notice_required(lt):
                rules.append(f"{self.notice_required(lt)} days of notice")
            types.append({"name": lt.name, "code": lt.code, "rules": rules or ["no fixed limit"],
                          "note": lt.note})
        month, day = self.year_start
        return {
            "organization": self.organization,
            "leave_year_starts": f"{datetime.date(2001, month, day):%d %B}",
            "weekend": [("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[i]
                        for i in sorted(self.weekend)],
            "backdate_days": self.backdate_days,
            "leave_types": types,
            "upcoming_holidays": [{"date": d.isoformat(), "name": n}
                                  for d, n in self.upcoming_holidays(today)],
            "restricted_holidays": [{"date": d.isoformat(), "name": n}
                                    for d, n in sorted(self.restricted_holidays.items())],
        }


def _int(value, where, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise PolicyError(f"{where}: expected a whole number of at least {minimum}, got {value!r}.")
    return value


def _parse_leave_type(key, raw):
    where = f"leave_types.{key}"
    if not isinstance(raw, dict):
        raise PolicyError(f"{where}: expected a block of settings.")
    if not raw.get("name") or not raw.get("code"):
        raise PolicyError(f"{where}: 'name' and 'code' are required.")
    count = raw.get("count", "working")
    if count not in ("working", "calendar"):
        raise PolicyError(f"{where}.count: use 'working' or 'calendar', got {count!r}.")
    accrual = raw.get("accrual") or {}
    max_req = raw.get("max_per_request")
    max_days = max_req.get("days") if isinstance(max_req, dict) else max_req
    return LeaveType(
        key=key,
        name=str(raw["name"]),
        code=str(raw["code"]),
        aliases=tuple(str(a) for a in (raw.get("aliases") or [])),
        annual_quota=_int(raw["annual_quota"], f"{where}.annual_quota") if "annual_quota" in raw else None,
        accrual_per_working_days=(_int(accrual["per_working_days"], f"{where}.accrual.per_working_days", 1)
                                  if "per_working_days" in accrual else None),
        accrual_annual_cap=(_int(accrual["annual_cap"], f"{where}.accrual.annual_cap")
                            if "annual_cap" in accrual else None),
        count=count,
        max_days=_int(max_days, f"{where}.max_per_request", 1) if max_days is not None else None,
        notice_days=_int(raw["notice_days"], f"{where}.notice_days") if "notice_days" in raw else None,
        needs_manager_approval=bool(raw.get("needs_manager_approval", False)),
        restricted_holiday=bool(raw.get("restricted_holiday", False)),
        note=str(raw.get("note", "")),
    )


def load_policy(path):
    """Read the policy file and return a Policy. Raises PolicyError with a clear message if it is wrong."""
    path = pathlib.Path(path)
    if not path.is_file():
        raise PolicyError(f"Policy file not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise PolicyError(f"{path.name} is not valid YAML: {e}") from None
    if not isinstance(raw, dict):
        raise PolicyError(f"{path.name} is empty or not a set of settings.")

    start = raw.get("leave_year_start") or {"month": 1, "day": 1}
    month, day = _int(start.get("month"), "leave_year_start.month", 1), _int(start.get("day"), "leave_year_start.day", 1)
    try:
        datetime.date(2001, month, day)
    except ValueError:
        raise PolicyError(f"leave_year_start: {month}/{day} is not a real date.") from None

    weekend = raw.get("weekend", [5, 6])
    if not isinstance(weekend, list) or any(not isinstance(w, int) or not 0 <= w <= 6 for w in weekend):
        raise PolicyError("weekend: use a list of numbers from 0 (Monday) to 6 (Sunday).")

    holidays = {_to_date(d, "holidays"): str(n) for d, n in (raw.get("holidays") or {}).items()}
    restricted = {_to_date(d, "restricted_holidays"): str(n)
                  for d, n in (raw.get("restricted_holidays") or {}).items()}

    types = {}
    for key, block in (raw.get("leave_types") or {}).items():
        types[str(key)] = _parse_leave_type(str(key), block)
    if not types:
        raise PolicyError("leave_types: define at least one leave type.")
    codes = [t.code.lower() for t in types.values()]
    if len(codes) != len(set(codes)):
        raise PolicyError("leave_types: two leave types share the same code.")

    return Policy(
        organization=str(raw.get("organization", "")),
        timezone=str(raw.get("timezone", "UTC")),
        year_start=(month, day),
        weekend=weekend,
        backdate_days=_int(raw.get("backdate_days", 0), "backdate_days"),
        notice_days=_int(raw.get("notice_days", 0), "notice_days"),
        holidays=holidays,
        restricted_holidays=restricted,
        leave_types=types,
    )