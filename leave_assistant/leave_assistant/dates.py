"""Understands date phrases such as 'next Friday', '15 December' or '2026-12-15'.

Code does the date maths, never the language model.
"""
import datetime
import re

WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4,
            "saturday": 5, "sunday": 6, "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4,
            "sat": 5, "sun": 6}
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


class DateError(ValueError):
    """The text could not be understood as a date."""


def _make(year, month, day, original):
    try:
        return datetime.date(int(year), int(month), int(day))
    except ValueError:
        raise DateError(f"'{original}' is not a real calendar date.")


def parse_date(text, today):
    """Return a datetime.date. 'next friday' means the Friday of next week,
    'friday' or 'this friday' the coming one. Day comes before month in 12/05/2026."""
    original = str(text)
    t = re.sub(r"\s+", " ", original.strip().lower().rstrip(".,"))
    if not t:
        raise DateError("No date was given.")

    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        return _make(m[1], m[2], m[3], original)
    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", t)
    if m:
        return _make(m[3], m[2], m[1], original)

    relative = {"today": 0, "tomorrow": 1, "day after tomorrow": 2, "yesterday": -1}
    if t in relative:
        return today + datetime.timedelta(days=relative[t])
    m = re.fullmatch(r"in (\d+) days?", t)
    if m:
        return today + datetime.timedelta(days=int(m[1]))

    m = re.fullmatch(r"(?:(this|next|coming) )?([a-z]+)", t)
    if m and m[2] in WEEKDAYS:
        wd = WEEKDAYS[m[2]]
        if m[1] == "next":
            return today + datetime.timedelta(days=7 - today.weekday() + wd)
        ahead = (wd - today.weekday()) % 7
        if ahead == 0 and m[1] != "this":
            ahead = 7
        return today + datetime.timedelta(days=ahead)

    for pattern, day_first in ((r"(\d{1,2})(?:st|nd|rd|th)? ([a-z]+)(?:,? (\d{4}))?", True),
                               (r"([a-z]+) (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?", False)):
        m = re.fullmatch(pattern, t)
        if m:
            day, mon = (m[1], m[2]) if day_first else (m[2], m[1])
            if mon[:3] in MONTHS:
                year = int(m[3]) if m[3] else today.year
                d = _make(year, MONTHS[mon[:3]], day, original)
                if not m[3] and d < today:
                    d = _make(year + 1, MONTHS[mon[:3]], day, original)
                return d
    raise DateError(f"I could not understand the date '{original}'. "
                    "Try '2026-12-15', '15 December' or 'next Friday'.")
