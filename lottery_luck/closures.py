"""Known days with no draw. Issue math and candidate dates both skip these."""

from __future__ import annotations

from datetime import date, timedelta

# 福彩 3D 2026045 的开奖日是 2026-02-24，2 月 14 日至 23 日停售。
CLOSURE_RANGES = (
    (date(2026, 2, 14), date(2026, 2, 23)),
)


def is_closed(day: date) -> bool:
    return any(start <= day <= end for start, end in CLOSURE_RANGES)


def next_open_day(day: date) -> date:
    """First day after ``day`` that is not inside a closure."""
    current = day + timedelta(days=1)
    while is_closed(current):
        current += timedelta(days=1)
    return current


def open_days_between(start: date, end: date) -> int:
    """Open days in the half-open span (start, end]."""
    if end <= start:
        return 0
    count = 0
    current = start + timedelta(days=1)
    while current <= end:
        if not is_closed(current):
            count += 1
        current += timedelta(days=1)
    return count
