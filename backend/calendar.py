from __future__ import annotations

from calendar import monthrange
from datetime import date
import os


def historical_issue_periods() -> list[tuple[int, date, date]]:
    periods: list[tuple[int, date, date]] = []
    number = 1
    start_month = date.fromisoformat(os.getenv("ISSUE_CALENDAR_START", "2030-01-01"))
    year, month, half = start_month.year, start_month.month, 2
    while number <= 23:
        if half == 1:
            start, end = date(year, month, 1), date(year, month, 15)
            half = 2
        else:
            start, end = date(year, month, 16), date(year, month, monthrange(year, month)[1])
            half = 1
            month += 1
            if month == 13:
                year, month = year + 1, 1
        periods.append((number, start, end))
        number += 1
    periods.append((24, date(year, month, 1), date(year, month, monthrange(year, month)[1])))
    return periods


def default_period_for_issue(number: int) -> tuple[date, date]:
    if 1 <= number <= 24:
        _, start, end = historical_issue_periods()[number - 1]
        return start, end
    _, last_start, _ = historical_issue_periods()[-1]
    offset = last_start.month - 1 + number - 24
    year = last_start.year + offset // 12
    month = offset % 12 + 1
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])
