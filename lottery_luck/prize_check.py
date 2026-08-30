"""Decide which prize grade one ticket won against one draw.

``grade_for`` is a pure function over already parsed numbers: no database, no
money. It only answers "which grade key", and that key is deliberately the same
string ``draw_detail.normalized_grades`` produces, so the settlement layer can
look the amount up by key. The backtest in P0-4 reuses it the same way.

Grade tables come from ``docs/execution/domain-reference.md`` section 2 and must
not be edited from memory.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from .draw_detail import grade_display_name
from .rules import GAME_RULES

DIGIT_GAMES = ("3d", "pl3")
POSITIONAL_GAMES = ("3d", "pl3", "pl5")

DIRECT_PLAY = "direct"
GROUP3_PLAY = "group3"
GROUP6_PLAY = "group6"
# 号码篮里数字彩条目的直选写作 straight（web/tools.js normalizeEntry），
# 而接口契约里写作 direct，两种都接受。
DIRECT_PLAY_ALIASES = frozenset({"", DIRECT_PLAY, "straight"})
# 快乐8 的「选N」在号码篮里不落到条目上，N 一律由号码个数决定；
# 契约里出现的 x{N} 只作说明，不参与判定。
KL8_PLAY_PATTERN = re.compile(r"^x\d+$")
KL8_MIN_PICKS = 1
KL8_MAX_PICKS = 10

# 命中组合 → 奖级 key。key 与 draw_detail.normalized_grades 的产出一致。
SSQ_GRADES = {
    (6, 1): "1",
    (6, 0): "2",
    (5, 1): "3",
    (5, 0): "4",
    (4, 1): "4",
    (4, 0): "5",
    (3, 1): "5",
    (2, 1): "6",
    (1, 1): "6",
    (0, 1): "6",
}
QLC_GRADES = {
    (7, 0): "1",
    (6, 1): "2",
    (6, 0): "3",
    (5, 1): "4",
    (5, 0): "5",
    (4, 1): "6",
    (4, 0): "7",
}
DLT_GRADES = {
    (5, 2): "一等奖",
    (5, 1): "二等奖",
    (5, 0): "三等奖",
    (4, 2): "四等奖",
    (4, 1): "五等奖",
    (3, 2): "六等奖",
    (4, 0): "七等奖",
    (3, 1): "八等奖",
    (2, 2): "八等奖",
    (3, 0): "九等奖",
    (1, 2): "九等奖",
    (2, 1): "九等奖",
    (0, 2): "九等奖",
}
DIGIT_GRADE_KEYS = {
    "3d": {DIRECT_PLAY: "1", GROUP3_PLAY: "2", GROUP6_PLAY: "3"},
    "pl3": {DIRECT_PLAY: "直选", GROUP3_PLAY: "组选3", GROUP6_PLAY: "组选6"},
}
PL5_GRADE_KEY = "一等奖"

# 固定单注奖金（domain-reference 第 2 节）。浮动奖级不在表内，缺当期数据时
# 由结算层标记为「奖金待官方公布」。快乐8 逐期变化，永远没有固定表。
FIXED_AMOUNTS: dict[str, dict[str, Decimal]] = {
    "ssq": {
        "3": Decimal("3000"),
        "4": Decimal("200"),
        "5": Decimal("10"),
        "6": Decimal("5"),
    },
    "qlc": {
        "4": Decimal("200"),
        "5": Decimal("50"),
        "6": Decimal("10"),
        "7": Decimal("5"),
    },
    "dlt": {
        "三等奖": Decimal("10000"),
        "四等奖": Decimal("3000"),
        "五等奖": Decimal("300"),
        "六等奖": Decimal("200"),
        "七等奖": Decimal("100"),
        "八等奖": Decimal("15"),
        "九等奖": Decimal("5"),
    },
    "3d": {"1": Decimal("1040"), "2": Decimal("346"), "3": Decimal("173")},
    "pl3": {"直选": Decimal("1040"), "组选3": Decimal("346"), "组选6": Decimal("173")},
    "pl5": {PL5_GRADE_KEY: Decimal("100000")},
    "kl8": {},
}


def grade_for(
    game_key: str,
    entry: dict[str, Any],
    draw: dict[str, Any],
) -> dict[str, Any] | None:
    """Grade one ticket against one draw, or None when it did not win."""
    game = _require_game(game_key)
    main = _validated_main(game, entry.get("main"))
    special = _validated_special(game, entry.get("special"))
    draw_main = _canonical_numbers(game, draw.get("main_numbers"), "开奖号码")
    draw_special = _canonical_numbers(game, draw.get("special_numbers"), "开奖特别号")

    if game in DIGIT_GAMES:
        return _digit_grade(game, main, entry.get("play_type"), draw_main)
    if game == "pl5":
        return _pl5_grade(main, draw_main)
    if game == "kl8":
        return _kl8_grade(main, draw_main)
    return _lotto_grade(game, main, special, draw_main, draw_special)


def _lotto_grade(
    game_key: str,
    main: list[str],
    special: list[str],
    draw_main: list[str],
    draw_special: list[str],
) -> dict[str, Any] | None:
    hit_main = _hits(main, draw_main)
    # 七乐彩玩家只选 7 个基本号，特别号是从开奖里产生的，能命中它的
    # 只可能是玩家的基本号；双色球/大乐透则用玩家自己的特别区选号。
    picked_for_special = main if game_key == "qlc" else special
    hit_special = _hits(picked_for_special, draw_special)
    table = {"ssq": SSQ_GRADES, "qlc": QLC_GRADES, "dlt": DLT_GRADES}[game_key]
    grade_key = table.get((len(hit_main), len(hit_special)))
    if grade_key is None:
        return None
    return _grade(game_key, grade_key, hit_main, hit_special)


def _digit_grade(
    game_key: str,
    main: list[str],
    raw_play_type: Any,
    draw_main: list[str],
) -> dict[str, Any] | None:
    play_type = _normalize_play_type(game_key, raw_play_type)
    distinct_drawn = len(set(draw_main))
    if play_type == DIRECT_PLAY:
        won = main == draw_main
    elif play_type == GROUP3_PLAY:
        won = distinct_drawn == 2 and sorted(main) == sorted(draw_main)
    else:
        won = distinct_drawn == len(draw_main) and set(main) == set(draw_main)
    if not won:
        return None
    return _grade(game_key, DIGIT_GRADE_KEYS[game_key][play_type], list(main), [])


def _pl5_grade(main: list[str], draw_main: list[str]) -> dict[str, Any] | None:
    if main != draw_main:
        return None
    return _grade("pl5", PL5_GRADE_KEY, list(main), [])


def _kl8_grade(main: list[str], draw_main: list[str]) -> dict[str, Any]:
    """快乐8 always yields a key; whether it pays is the settlement layer's call."""
    hit_main = _hits(main, draw_main)
    grade_key = f"x{len(main)}z{len(hit_main)}"
    return _grade("kl8", grade_key, hit_main, [])


def _grade(
    game_key: str,
    grade_key: str,
    hit_main: list[str],
    hit_special: list[str],
) -> dict[str, Any]:
    return {
        "grade_key": grade_key,
        "grade_name": grade_display_name(game_key, grade_key),
        "hit_main": list(hit_main),
        "hit_special": list(hit_special),
    }


def _hits(picked: list[str], drawn: list[str]) -> list[str]:
    drawn_set = set(drawn)
    return [number for number in picked if number in drawn_set]


def _normalize_play_type(game_key: str, raw: Any) -> str:
    play_type = str(raw or "").strip().lower()
    if game_key in DIGIT_GAMES:
        if play_type in DIRECT_PLAY_ALIASES:
            return DIRECT_PLAY
        if play_type in (GROUP3_PLAY, GROUP6_PLAY):
            return play_type
        raise ValueError(f"不支持的玩法：{raw}")
    if play_type in DIRECT_PLAY_ALIASES or KL8_PLAY_PATTERN.match(play_type):
        return DIRECT_PLAY
    raise ValueError(f"不支持的玩法：{raw}")


def _require_game(game_key: str) -> str:
    game = str(game_key or "").strip().lower()
    if game not in GAME_RULES:
        raise ValueError(f"不支持的彩种：{game_key}")
    return game


def _validated_main(game_key: str, raw: Any) -> list[str]:
    rule = GAME_RULES[game_key]
    numbers = _canonical_numbers(game_key, raw, "号码")
    if game_key == "kl8":
        if not KL8_MIN_PICKS <= len(numbers) <= KL8_MAX_PICKS:
            raise ValueError(f"快乐8每注需选 {KL8_MIN_PICKS}–{KL8_MAX_PICKS} 个号码")
    elif len(numbers) != rule.main_count:
        unit = "位数字" if game_key in POSITIONAL_GAMES else "个号码"
        raise ValueError(f"{rule.name}每注需要 {rule.main_count}{unit}")
    _require_in_range(numbers, rule.main_range, f"{rule.name}号码")
    if not rule.allow_repeat and len(set(numbers)) != len(numbers):
        raise ValueError(f"{rule.name}号码不能重复")
    return numbers


def _validated_special(game_key: str, raw: Any) -> list[str]:
    rule = GAME_RULES[game_key]
    # 只有双色球和大乐透由玩家另选特别区号码。
    expected = rule.special_count if game_key in ("ssq", "dlt") else 0
    numbers = _canonical_numbers(game_key, raw, "特别号")
    if len(numbers) != expected:
        if expected == 0:
            raise ValueError(f"{rule.name}不需要填特别号")
        raise ValueError(f"{rule.name}每注需要 {expected} 个特别号")
    if expected:
        _require_in_range(numbers, rule.special_range, f"{rule.name}特别号")
        if len(set(numbers)) != len(numbers):
            raise ValueError(f"{rule.name}特别号不能重复")
    return numbers


def _require_in_range(numbers: list[str], allowed: range, label: str) -> None:
    for number in numbers:
        if int(number) not in allowed:
            raise ValueError(
                f"{label}必须在 {allowed.start}–{allowed.stop - 1} 之间，收到 {number}"
            )


def _canonical_numbers(game_key: str, raw: Any, label: str) -> list[str]:
    """Numbers arrive as ints or strings, padded or not; pin one spelling.

    福彩/体彩 store lottery numbers zero padded (``04``) and digit games store a
    bare digit (``4``), so ``"4"`` and ``"04"`` have to compare equal for ssq but
    stay single characters for 3d.
    """
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f"{label}必须是一组数字")
    padded = game_key not in POSITIONAL_GAMES
    numbers = []
    for value in raw:
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label}含非数字内容：{value}") from exc
        numbers.append(f"{number:02d}" if padded else str(number))
    return numbers
