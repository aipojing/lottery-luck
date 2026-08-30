"""Read-only routes behind the draw detail page.

``GET /api/draws/{game_key}`` pages through a game's draws, newest first.
``GET /api/draws/{game_key}/{issue}`` returns one draw with its prize grades.

Both are public and change at most once a day, so they carry the shared cache
headers every other public read route uses.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from .draw_detail import first_prize_distribution, normalized_grades
from .http_cache import public_cache
from .plan_routes import get_repository
from .repository import LotteryRepository
from .rules import GAME_RULES

router = APIRouter(prefix="/api/draws")

DRAW_NOT_FOUND_DETAIL = "该期开奖数据不存在"
BEFORE_ISSUE_DETAIL = "before_issue must be an issue number"
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50
MAX_ISSUE_LENGTH = 32

PageLimit = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]
BeforeIssue = Annotated[str | None, Query(max_length=MAX_ISSUE_LENGTH)]


@router.get("/{game_key}", dependencies=[Depends(public_cache)])
def draw_list(
    game_key: str,
    repo: Annotated[LotteryRepository, Depends(get_repository)],
    limit: PageLimit = DEFAULT_PAGE_SIZE,
    before_issue: BeforeIssue = None,
) -> dict[str, Any]:
    game = _require_game(game_key)
    cursor = _normalize_before_issue(before_issue)
    # One extra row answers "is there another page" without a second query.
    rows = repo.draws_page(game, before_issue=cursor, limit=limit + 1)
    return {
        "game_key": game,
        "items": [_list_item(row) for row in rows[:limit]],
        "has_more": len(rows) > limit,
    }


@router.get("/{game_key}/{issue}", dependencies=[Depends(public_cache)])
def draw_detail(
    game_key: str,
    issue: str,
    repo: Annotated[LotteryRepository, Depends(get_repository)],
) -> dict[str, Any]:
    game = _require_game(game_key)
    bundle = repo.draw_detail(game, _require_issue(issue))
    if bundle is None:
        raise HTTPException(status_code=404, detail=DRAW_NOT_FOUND_DETAIL)

    draw = bundle["draw"]
    grades = normalized_grades(game, bundle["prize_rows"], draw.get("prizegrades_json"))
    return {
        **_list_item(draw),
        "game_key": game,
        "sales": _text(draw.get("sales")),
        "pool_money": _text(draw.get("pool_money")),
        "first_prize_distribution": first_prize_distribution(game, draw.get("content")),
        "grades": [_serialized_grade(grade) for grade in grades],
        "prev_issue": bundle["prev_issue"],
        "next_issue": bundle["next_issue"],
        "details_url": _text(draw.get("details_url")),
        "video_url": _text(draw.get("video_url")),
    }


def _require_game(game_key: str) -> str:
    game = str(game_key or "").strip().lower()
    if game not in GAME_RULES:
        raise HTTPException(status_code=404, detail=f"unsupported game_key: {game}")
    return game


def _require_issue(issue: str) -> str:
    """Issues are digit strings; anything else simply has no draw behind it."""
    cleaned = str(issue or "").strip()
    if not cleaned.isdigit() or len(cleaned) > MAX_ISSUE_LENGTH:
        raise HTTPException(status_code=404, detail=DRAW_NOT_FOUND_DETAIL)
    return cleaned


def _normalize_before_issue(before_issue: str | None) -> str | None:
    cleaned = str(before_issue or "").strip()
    if not cleaned:
        return None
    if not cleaned.isdigit():
        raise HTTPException(status_code=422, detail=BEFORE_ISSUE_DETAIL)
    return cleaned


def _list_item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "issue": _text(row.get("issue")),
        "draw_date": _text(row.get("draw_date")),
        "week": _text(row.get("week")),
        "main_numbers": _numbers(row.get("red_numbers")),
        "special_numbers": _numbers(row.get("blue_number")),
    }


def _numbers(raw: Any) -> list[str]:
    """Stored numbers keep the provider's own padding: 双色球 04, 福彩3D 4."""
    return [part.strip() for part in _text(raw).split(",") if part.strip()]


def _serialized_grade(grade: dict[str, Any]) -> dict[str, Any]:
    amount = grade["single_amount"]
    return {
        **grade,
        "single_amount": str(amount) if isinstance(amount, Decimal) else None,
    }


def _text(value: Any) -> str:
    return "" if value is None else str(value)
