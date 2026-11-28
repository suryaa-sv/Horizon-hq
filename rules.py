"""Pure business rules (no Flask, no database) - easy to read and to test."""

import calendar
from datetime import date, datetime, timedelta

SUNDAY = 6   # date.weekday(): Monday=0 ... Sunday=6


def parse_date(text):
    """Turn 'YYYY-MM-DD' into a date. Returns None if the text is not a valid date."""
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def calculate_leave_days(from_date, to_date):
    """Count the days from from_date to to_date (both included), skipping Sundays."""
    days = 0
    current = from_date
    while current <= to_date:
        if current.weekday() != SUNDAY:      # Sundays are not counted as leave
            days += 1
        current += timedelta(days=1)
    return days


def ranges_overlap(start1, end1, start2, end2):
    """Two date ranges overlap when: start1 <= end2 AND end1 >= start2."""
    return start1 <= end2 and end1 >= start2


# ---- Calendar helpers (used by the Calendar page) -------------------------
def parse_month(text):
    """Read '?month=2026-12' from the URL. Falls back to the current month."""
    try:
        parsed = datetime.strptime(text, "%Y-%m")
        return parsed.year, parsed.month
    except (ValueError, TypeError):
        today = date.today()
        return today.year, today.month


def shift_month(year, month, delta):
    """Move forward / backward by whole months, e.g. (2026, 12, +1) -> (2027, 1)."""
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def build_month_grid(year, month, leaves):
    """Build the weeks of a month; each day lists the leaves that cover it.

    `leaves` is a list of rows with: full_name, leave_type, status, from_date, to_date.
    Returns a list of weeks (Monday first), each week being a list of 7 day-dicts.
    """
    parsed = [
        {
            "name": leave["full_name"].split()[0],
            "leave_type": leave["leave_type"],
            "status": leave["status"],
            "start": parse_date(leave["from_date"]),
            "end": parse_date(leave["to_date"]),
        }
        for leave in leaves
    ]
    today = date.today()
    weeks = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        cells = []
        for day in week:
            cells.append({
                "date": day,
                "in_month": day.month == month,
                "is_sunday": day.weekday() == SUNDAY,
                "is_today": day == today,
                "entries": [p for p in parsed if p["start"] <= day <= p["end"]],
            })
        weeks.append(cells)
    return weeks
