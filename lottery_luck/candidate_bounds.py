"""筛选和回测的代价上限。

不可能的比例在枚举前返回；可重复玩法不再一次展开全部笛卡尔积。
"""

from __future__ import annotations

from itertools import combinations, product
from typing import Any

from .rules import GAME_RULES


MAX_CANDIDATE_COMBINATIONS = 20_000
PUBLIC_ANALYSIS_WINDOW = 120
MAX_POOL_ENTRIES = 30
MAX_POOL_MAIN = 20
MAX_POOL_SPECIAL = 5


def ratio_request_is_impossible(game_key: str, conditions: dict[str, Any]) -> bool:
    """左右之和对不上主号个数时，任何组合都过不了，不必枚举。"""
    main_count = GAME_RULES[game_key].main_count
    zone_parts = 4 if game_key == "kl8" else 3
    checks = (
        ("odd_even", 2),
        ("prime_composite", 2),
        ("mod3", 3),
        ("zone", zone_parts),
    )
    if any(_ratio_parts_impossible(conditions.get(key), parts, main_count) for key, parts in checks):
        return True
    sum_min = conditions.get("sum_min")
    sum_max = conditions.get("sum_max")
    if sum_min is not None and sum_max is not None and sum_min > sum_max:
        return True
    return int(conditions.get("min_hot") or 0) > main_count


def capped_product(
    digits: list[int],
    repeat: int,
    limit: int = MAX_CANDIDATE_COMBINATIONS,
) -> list[tuple[int, ...]]:
    result: list[tuple[int, ...]] = []
    if repeat <= 0 or not digits or limit <= 0:
        return result
    for values in product(digits, repeat=repeat):
        result.append(tuple(values))
        if len(result) >= limit:
            break
    return result


def capped_combinations(
    pool: list[int],
    count: int,
    limit: int = MAX_CANDIDATE_COMBINATIONS,
) -> list[tuple[int, ...]]:
    result: list[tuple[int, ...]] = []
    if count <= 0 or count > len(pool) or limit <= 0:
        return result
    for values in combinations(pool, count):
        result.append(values)
        if len(result) >= limit:
            break
    return result


def _ratio_parts_impossible(value: Any, part_count: int, total: int) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    pieces = text.split(":")
    if len(pieces) != part_count:
        return True
    try:
        numbers = [int(piece) for piece in pieces]
    except ValueError:
        return True
    if any(number < 0 for number in numbers):
        return True
    return sum(numbers) != total
