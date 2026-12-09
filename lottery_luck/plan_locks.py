"""开奖日过后不再允许替换方案里的号码。"""

from __future__ import annotations

from datetime import date
from typing import Any

from .clock import beijing_today

ENTRIES_LOCKED_MESSAGE = "entries locked"


def entries_are_locked(plan: Any, updates: dict[str, Any]) -> bool:
    if "entries" not in updates:
        return False
    return _draw_day_has_passed(plan["target_draw_date"])


def _draw_day_has_passed(value: Any) -> bool:
    text = str(value or "")[:10]
    try:
        target = date.fromisoformat(text)
    except ValueError:
        return False
    return target < beijing_today()
