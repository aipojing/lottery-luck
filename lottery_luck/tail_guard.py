"""让选号遵守「宜避尾数」，并保证号码里至少出现一个「宜选尾数」。

尾数 = 号码 % 10；福彩3D/排列3/排列5 的每一位本身就是 0–9 的数字，尾数即该数字本身。
所有函数都是纯函数，只返回新元组/列表，不修改入参。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .personal import DIGIT_ELEMENT

Ranked = Sequence[tuple[int, float]]


@dataclass(frozen=True)
class TailPlan:
    """一次起盘对外展示的宜选尾数与宜避尾数（两者不相交）。"""

    lucky: tuple[int, ...]
    avoid: tuple[int, ...]

    def with_avoid(self, avoid: Sequence[int]) -> "TailPlan":
        return TailPlan(lucky=self.lucky, avoid=tuple(avoid))


def element_tails(elements: Iterable[str]) -> tuple[int, ...]:
    wanted = set(elements)
    return tuple(digit for digit, element in DIGIT_ELEMENT.items() if element in wanted)


def build_tail_plan(
    favorable_elements: Iterable[str],
    avoid_elements: Iterable[str],
    extra_lucky: Iterable[int] = (),
) -> TailPlan:
    """宜选 = 喜用五行尾数 + AI 偏好尾数；凡属宜避的一律从宜选里剔除。"""
    avoid = element_tails(avoid_elements)
    lucky: list[int] = []
    for tail in (*element_tails(favorable_elements), *(int(value) % 10 for value in extra_lucky)):
        if tail not in avoid and tail not in lucky:
            lucky.append(tail)
    return TailPlan(lucky=tuple(lucky), avoid=avoid)


def allowed_candidates(
    candidates: Iterable[int], avoid: Sequence[int], needed: int
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """剔除宜避尾数的号码；剩余不足 needed 时按整条尾数逐个放开（兜底）。

    返回 (可选号码, 实际仍在避开的尾数)。放开的尾数会从返回的宜避列表里去掉，
    调用方据此收窄展示，保证「可选号码」与「宜避尾数」永不相交。
    """
    pool = tuple(candidates)
    remaining = tuple(avoid)
    while remaining and _count_clear(pool, remaining) < needed:
        remaining = _relax_one(pool, remaining)
    return tuple(number for number in pool if number % 10 not in remaining), remaining


def _count_clear(pool: Sequence[int], avoid: Sequence[int]) -> int:
    return sum(1 for number in pool if number % 10 not in avoid)


def _relax_one(pool: Sequence[int], avoid: Sequence[int]) -> tuple[int, ...]:
    """先放开能释放最多号码的尾数，同数量时放开数字较大的，结果确定。"""
    released = max(avoid, key=lambda tail: (sum(1 for n in pool if n % 10 == tail), tail))
    return tuple(tail for tail in avoid if tail != released)


def has_lucky(numbers: Iterable[int], lucky: Sequence[int]) -> bool:
    return any(number % 10 in lucky for number in numbers)


def pick_with_lucky(ranked: Ranked, count: int, lucky: Sequence[int]) -> list[tuple[int, float]]:
    """取排名前 count 个；若都不含宜选尾数，用排名最高的宜选号替换第 count 名。"""
    top = list(ranked[:count])
    if not top or not lucky or has_lucky((number for number, _ in top), lucky):
        return top
    best_lucky = next((item for item in ranked[count:] if item[0] % 10 in lucky), None)
    if best_lucky is None:
        return top
    return [*top[:-1], best_lucky]


def ensure_lucky_position(per_position: Sequence[Ranked], lucky: Sequence[int]) -> list[tuple[int, float]]:
    """逐位取最高分；若每一位都不含宜选数字，把换掉代价最小的那一位换成该位最好的宜选数字。"""
    picked = [ranked[0] for ranked in per_position]
    if not lucky or has_lucky((number for number, _ in picked), lucky):
        return picked
    swaps = [
        (picked[index][1] - option[1], index, option)
        for index, ranked in enumerate(per_position)
        for option in [next((item for item in ranked if item[0] % 10 in lucky), None)]
        if option is not None
    ]
    if not swaps:
        return picked
    _, index, option = min(swaps, key=lambda swap: (swap[0], swap[1]))
    return [option if position == index else item for position, item in enumerate(picked)]


def avoid_all_same(per_position: Sequence[Ranked], picked: Sequence[tuple[int, float]]) -> list[tuple[int, float]]:
    """逐位取号时若每一位都是同一个数字（如 000），把换掉代价最小的那一位换成该位次优的不同数字。

    候选都来自已剔除宜避尾数的 per_position，替换后仍不含宜避数字；被换掉的数字还留在其他位，
    宜选数字也不会因此消失。
    """
    current = list(picked)
    if len(current) < 2 or len({number for number, _ in current}) > 1:
        return current
    repeated = current[0][0]
    swaps = [
        (current[index][1] - option[1], index, option)
        for index, ranked in enumerate(per_position)
        for option in [next((item for item in ranked if item[0] != repeated), None)]
        if option is not None
    ]
    if not swaps:
        return current
    _, index, option = min(swaps, key=lambda swap: (swap[0], swap[1]))
    return [option if position == index else item for position, item in enumerate(current)]
