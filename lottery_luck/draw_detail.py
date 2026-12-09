"""Normalize the prize grade rows of one draw into a single shape.

The two providers store prize grades differently: 福彩 (ssq/qlc/kl8/3d) fills the
``prizegrades`` table, 体彩 (dlt/pl3/pl5) embeds a JSON array in
``draws.prizegrades_json``. This module flattens both into

    {"grade_key", "grade_name", "winners", "single_amount"}

so that the draw detail page — and the prize checker that reuses it — never has
to know which provider a draw came from.

Domain facts (grade names, the 3d fixed amounts, the 派奖 filter) come from
``docs/execution/domain-reference.md`` sections 2 and 3.
"""

from __future__ import annotations

import json
import logging
import re
from decimal import Decimal, InvalidOperation
from typing import Any

LOGGER = logging.getLogger(__name__)

CWL_GAMES = ("ssq", "qlc", "kl8", "3d")
SPORTS_GAMES = ("dlt", "pl3", "pl5")

# 体彩 marks activity add-on rows with 派奖; they are not a real prize grade.
BONUS_ROUND_MARKER = "派奖"
# Both providers use a placeholder instead of leaving the amount out.
MISSING_AMOUNT_VALUES = frozenset({"", "-1"})

CWL_GRADE_NAMES = {
    "1": "一等奖",
    "2": "二等奖",
    "3": "三等奖",
    "4": "四等奖",
    "5": "五等奖",
    "6": "六等奖",
    "7": "七等奖",
}

# 3d prize money in the database is unusable (blank recently, a per-issue total
# historically), so the amounts are pinned to the official fixed table and the
# three rows are always rendered.
THREE_D_GRADE_NAMES = {"1": "直选", "2": "组选3", "3": "组选6"}
THREE_D_FIXED_AMOUNTS = {
    "1": Decimal("1040"),
    "2": Decimal("346"),
    "3": Decimal("173"),
}

KL8_GRADE_PATTERN = re.compile(r"^x(\d+)z(\d+)$")


def normalized_grades(
    game_key: str,
    prize_rows: list[dict[str, Any]],
    prizegrades_json: str | None,
) -> list[dict[str, Any]]:
    """Return the prize grades of one draw in provider independent form."""
    game = str(game_key or "").strip().lower()
    if game == "3d":
        return _three_d_grades(prize_rows)
    if game in CWL_GAMES:
        return _cwl_grades_with_json_fallback(game, prize_rows, prizegrades_json)
    if game in SPORTS_GAMES:
        return _sports_grades(game, prizegrades_json)
    raise ValueError(f"unsupported game_key: {game_key}")


def draw_numbers(raw: Any) -> list[str]:
    """Split a stored number column, keeping the provider's own padding.

    福彩/体彩 write lottery numbers zero padded (``04,19,27``) and digit games
    write bare digits (``4,0,9``); both spellings are meaningful, so nothing is
    reformatted here.
    """
    if raw is None:
        return []
    return [part.strip() for part in str(raw).split(",") if part.strip()]


def first_prize_distribution(game_key: str, content: str | None) -> str | None:
    """Where the top prize fell, as 福彩 publishes it (`辽宁1注，四川1注，共3注。`).

    Only 福彩 fills ``draws.content`` with that sentence. 体彩 stores the draw
    timestamp in the same column, which is not a distribution at all, so those
    games report nothing rather than a misleading string.
    """
    game = str(game_key or "").strip().lower()
    if game not in CWL_GAMES:
        return None
    return str(content or "").strip() or None


def grade_display_name(game_key: str, grade_key: str) -> str:
    """Human readable name of one prize grade, in 票友 wording."""
    game = str(game_key or "").strip().lower()
    key = str(grade_key or "")
    if game == "3d":
        return THREE_D_GRADE_NAMES.get(key, key)
    if game == "kl8":
        return _kl8_grade_name(key)
    if game in ("ssq", "qlc"):
        return CWL_GRADE_NAMES.get(key, key)
    # 体彩 already ships Chinese grade names such as 一等奖(追加).
    return key


def _cwl_grades_with_json_fallback(
    game_key: str,
    prize_rows: list[dict[str, Any]],
    prizegrades_json: str | None,
) -> list[dict[str, Any]]:
    """Prefer prizegrades rows. New crawls only fill prizegrades_json."""
    grades = _cwl_grades(game_key, prize_rows)
    if grades:
        return grades
    return _cwl_grades(game_key, _rows_from_cwl_json(game_key, prizegrades_json))


def _rows_from_cwl_json(game_key: str, prizegrades_json: str | None) -> list[dict[str, Any]]:
    rows = []
    for item in _parse_prizegrades_json(game_key, prizegrades_json):
        mapped = _cwl_json_row(item)
        if mapped is not None:
            rows.append(mapped)
    return rows


def _cwl_json_row(item: Any) -> dict[str, str] | None:
    if not isinstance(item, dict):
        return None
    grade = _first_present(item, "type", "grade_type", "grade_index")
    if grade is None or not str(grade).strip():
        return None
    text = str(grade).strip()
    return {
        "grade_index": text,
        "grade_type": text,
        "type_num": _text_or_blank(_first_present(item, "typenum", "type_num")),
        "type_money": _text_or_blank(_first_present(item, "typemoney", "type_money")),
    }


def _first_present(item: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in item and item[key] is not None:
            return item[key]
    return None


def _text_or_blank(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _cwl_grades(
    game_key: str,
    prize_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    grades = []
    for row in prize_rows or []:
        grade_key = _cwl_grade_key(game_key, row)
        if not grade_key:
            continue
        grades.append(
            {
                "grade_key": grade_key,
                "grade_name": grade_display_name(game_key, grade_key),
                "winners": _winner_count(row.get("type_num")),
                "single_amount": _amount(row.get("type_money")),
            }
        )
    return grades


def _cwl_grade_key(game_key: str, row: dict[str, Any]) -> str:
    # kl8 encodes the play type in grade_type (x10z10); the others count grades.
    field = "grade_type" if game_key == "kl8" else "grade_index"
    return str(row.get(field) or "").strip()


def _three_d_grades(prize_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    winners_by_key = {
        str(row.get("grade_index") or "").strip(): _winner_count(row.get("type_num"))
        for row in prize_rows or []
    }
    return [
        {
            "grade_key": grade_key,
            "grade_name": THREE_D_GRADE_NAMES[grade_key],
            "winners": winners_by_key.get(grade_key),
            "single_amount": amount,
        }
        for grade_key, amount in THREE_D_FIXED_AMOUNTS.items()
    ]


def _sports_grades(
    game_key: str,
    prizegrades_json: str | None,
) -> list[dict[str, Any]]:
    grades = []
    for row in _parse_prizegrades_json(game_key, prizegrades_json):
        if not isinstance(row, dict):
            continue
        grade_key = str(row.get("prizeLevel") or "").strip()
        if not grade_key or BONUS_ROUND_MARKER in grade_key:
            continue
        grades.append(
            {
                "grade_key": grade_key,
                "grade_name": grade_display_name(game_key, grade_key),
                "winners": _winner_count(row.get("stakeCount")),
                "single_amount": _amount(row.get("stakeAmountFormat")),
            }
        )
    return grades


def _parse_prizegrades_json(
    game_key: str,
    prizegrades_json: str | None,
) -> list[Any]:
    if not prizegrades_json:
        return []
    try:
        parsed = json.loads(prizegrades_json)
    except (TypeError, ValueError):
        LOGGER.warning("unreadable prizegrades_json for game_key=%s", game_key)
        return []
    return parsed if isinstance(parsed, list) else []


def _kl8_grade_name(grade_key: str) -> str:
    match = KL8_GRADE_PATTERN.match(grade_key)
    if match is None:
        return grade_key
    return f"选{match.group(1)}中{match.group(2)}"


def _winner_count(raw: Any) -> int | None:
    """Winner counts arrive as strings, sometimes with thousands separators."""
    cleaned = _clean_number_text(raw)
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        return None


def _amount(raw: Any) -> Decimal | None:
    """Prize money as Decimal; float would lose the 4.5 元 快乐8 payouts."""
    cleaned = _clean_number_text(raw)
    if cleaned in MISSING_AMOUNT_VALUES:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _clean_number_text(raw: Any) -> str:
    if raw is None:
        return ""
    return str(raw).strip().replace(",", "")
