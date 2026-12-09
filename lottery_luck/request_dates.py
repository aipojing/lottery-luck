"""把查询参数里的日期收成确定的一天，非法值直接拒绝。"""

from __future__ import annotations

from datetime import date

from fastapi import HTTPException

TODAY_QUERY_ERROR = "today must be YYYY-MM-DD"


def require_query_date(value: str | None) -> date | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise HTTPException(status_code=400, detail=TODAY_QUERY_ERROR) from None
    if parsed.isoformat() != text:
        raise HTTPException(status_code=400, detail=TODAY_QUERY_ERROR)
    return parsed
