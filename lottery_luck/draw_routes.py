"""Routes for reading draws and for checking tickets against one of them.

``GET /api/draws/{game_key}`` pages through a game's draws, newest first.
``GET /api/draws/{game_key}/{issue}`` returns one draw with its prize grades.
``POST /api/prize-check/{game_key}`` grades a basket against one draw.

The two reads are public and change at most once a day, so they carry the shared
cache headers every other public read route uses. The check is a POST over the
caller's own numbers, so it is never cached.

``prize_check_router`` is a second router rather than another path on the draws
router: the URL contract puts it under ``/api/prize-check``, outside the
``/api/draws`` prefix.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from .draw_detail import draw_numbers, first_prize_distribution, normalized_grades
from .http_cache import public_cache
from .number_tools import ToolError, parse_ticket_lines
from .plan_routes import get_repository
from .prize_check import DrawNotFoundError, check_entries
from .repository import LotteryRepository
from .rules import GAME_RULES

router = APIRouter(prefix="/api/draws")
prize_check_router = APIRouter(prefix="/api/prize-check")

DRAW_NOT_FOUND_DETAIL = "该期开奖数据不存在"
BEFORE_ISSUE_DETAIL = "before_issue must be an issue number"
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50
MAX_ISSUE_LENGTH = 32

MAX_CHECKED_ENTRIES = 500
MAX_PASTED_TEXT_LENGTH = 100_000
NO_ENTRIES_DETAIL = "没有可核对的号码"
TOO_MANY_ENTRIES_DETAIL = f"一次最多核对 {MAX_CHECKED_ENTRIES} 注"
TEXT_UNSUPPORTED_DETAIL = "该彩种暂不支持粘贴号码"
# 快乐8 选十是最长的一注，留一点余量给未来彩种。
MAX_ENTRY_NUMBERS = 20
MAX_PLAY_TYPE_LENGTH = 16

PageLimit = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]
BeforeIssue = Annotated[str | None, Query(max_length=MAX_ISSUE_LENGTH)]
TicketNumber = StrictInt | str


class PrizeCheckEntry(BaseModel):
    """One single ticket. Composite tickets are expanded before they get here."""

    model_config = ConfigDict(extra="forbid", strict=True)

    main: list[TicketNumber] = Field(min_length=1, max_length=MAX_ENTRY_NUMBERS)
    special: list[TicketNumber] = Field(default_factory=list, max_length=MAX_ENTRY_NUMBERS)
    play_type: str | None = Field(default=None, max_length=MAX_PLAY_TYPE_LENGTH)
    add_on: StrictBool = False


class PrizeCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    issue: str | None = Field(default=None, max_length=MAX_ISSUE_LENGTH)
    entries: list[PrizeCheckEntry] = Field(
        default_factory=list, max_length=MAX_CHECKED_ENTRIES
    )
    # Pasted lines are parsed server side with 号码整理's own parser, so the two
    # tools can never disagree about what a readable ticket line looks like.
    text: str | None = Field(default=None, max_length=MAX_PASTED_TEXT_LENGTH)
    # 大乐透「按追加计算」勾选后作用于全部粘贴注。
    add_on: StrictBool = False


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
        "main_numbers": draw_numbers(row.get("red_numbers")),
        "special_numbers": draw_numbers(row.get("blue_number")),
    }


def _serialized_grade(grade: dict[str, Any]) -> dict[str, Any]:
    amount = grade["single_amount"]
    return {
        **grade,
        "single_amount": str(amount) if isinstance(amount, Decimal) else None,
    }


def _text(value: Any) -> str:
    return "" if value is None else str(value)


@prize_check_router.post("/{game_key}")
def prize_check(
    game_key: str,
    request: PrizeCheckRequest,
    repo: Annotated[LotteryRepository, Depends(get_repository)],
) -> dict[str, Any]:
    game = _require_game(game_key)
    entries, invalid_lines = _requested_entries(game, request)
    if not entries:
        raise HTTPException(status_code=422, detail=NO_ENTRIES_DETAIL)
    if len(entries) > MAX_CHECKED_ENTRIES:
        raise HTTPException(status_code=422, detail=TOO_MANY_ENTRIES_DETAIL)
    try:
        report = repo.check_entries(game, request.issue, entries)
    except DrawNotFoundError as exc:
        raise HTTPException(status_code=404, detail=DRAW_NOT_FOUND_DETAIL) from exc
    except ValueError as exc:
        # Malformed numbers are the caller's mistake, and the message names the line.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _serialized_report(report, invalid_lines)


def _requested_entries(
    game_key: str,
    request: PrizeCheckRequest,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Pasted text wins over structured entries when both are sent."""
    if not (request.text or "").strip():
        return [entry.model_dump() for entry in request.entries], []
    try:
        parsed, invalid_lines = parse_ticket_lines(game_key, request.text)
    except ToolError as exc:
        raise HTTPException(status_code=422, detail=TEXT_UNSUPPORTED_DETAIL) from exc
    return [{**entry, "add_on": request.add_on} for entry in parsed], invalid_lines


def _serialized_report(
    report: dict[str, Any],
    invalid_lines: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        **report,
        "results": [_serialized_result(result) for result in report["results"]],
        "totals": _serialized_totals(report["totals"]),
        "invalid_lines": invalid_lines,
    }


def _serialized_result(result: dict[str, Any]) -> dict[str, Any]:
    return {**result, "amount": _money(result["amount"]), "cost": _money(result["cost"])}


def _serialized_totals(totals: dict[str, Any]) -> dict[str, Any]:
    return {
        **totals,
        "cost": _money(totals["cost"]),
        "amount": _money(totals["amount"]),
        "net": _money(totals["net"]),
    }


def _money(value: Any) -> str | None:
    return str(value) if isinstance(value, Decimal) else None
