"""起盘结果里「宜避尾数 / 宜避号码 / 宜选尾数」与最终号码不能自相矛盾。"""

import itertools

import pytest

from lottery_luck.ai_features import AiFeature
from lottery_luck.personal import ELEMENTS, PersonalInput, stable_int
from lottery_luck.predictor import PredictionEngine
from lottery_luck.rules import GAME_RULES, GameRule
from lottery_luck.tail_guard import (
    TailPlan,
    allowed_candidates,
    build_tail_plan,
    avoid_all_same,
    ensure_lucky_position,
    pick_with_lucky,
)

NAMES = ("张三", "王小明", "欧阳娜娜", "Lily")
BIRTHS = ("1960-01-01", "1983-07-04", "1990-05-17", "2000-02-29")
HOURS = ("子", "午", "unknown")
TODAYS = ("2026-06-16", "2026-12-10", "2027-03-03")
MODES = ("steady", "windfall", "guard")


class SyntheticHistoryRepo:
    """确定性的伪历史开奖，让热冷/位置频率参与打分，又不依赖本地数据库。"""

    def __init__(self, size: int = 120) -> None:
        self.size = size
        self.cache: dict[str, list[dict[str, str]]] = {}

    def all_draws(self, game_key):
        if game_key not in self.cache:
            self.cache[game_key] = [self._draw(game_key, index) for index in range(self.size)]
        return self.cache[game_key]

    def recent_draws(self, game_key, limit=100):
        return self.all_draws(game_key)[:limit]

    def _draw(self, game_key, index):
        rule = GAME_RULES[game_key]
        pool = list(rule.main_range)
        count = rule.draw_main_count
        if rule.allow_repeat:
            main = [pool[stable_int(f"{game_key}|{index}|{pos}") % len(pool)] for pos in range(count)]
        else:
            main = sorted(sorted(pool, key=lambda n: stable_int(f"{game_key}|{index}|{n}"))[:count])
        special = ""
        if rule.special_range:
            specials = list(rule.special_range)
            special = ",".join(
                str(n) for n in sorted(specials, key=lambda n: stable_int(f"{game_key}|{index}|s{n}"))[
                    : rule.special_count
                ]
            )
        return {
            "issue": f"{index:05d}",
            "draw_date": "2026-01-01",
            "red_numbers": ",".join(str(n) for n in main),
            "blue_number": special,
        }


class VariedAiProvider:
    """按上下文给出不同的 AI 偏好，覆盖 AI 喜用尾数与宜避尾数撞车的情况。"""

    def extract(self, context):
        seed = stable_int(repr(sorted(context.items(), key=lambda item: item[0])))
        digits = [(seed >> (index * 4)) % 13 + 1 for index in range(10)]
        elements = [(seed >> (40 + index * 3)) % 7 + 1 for index in range(5)]
        return AiFeature(
            enabled=True,
            element_bias={key: value / sum(elements) for key, value in zip(ELEMENTS, elements)},
            digit_bias={str(index): value / sum(digits) for index, value in enumerate(digits)},
            lucky_themes=["测试"],
            explanation="测试特征。",
            confidence=0.6,
        )


def _personal(name, birth, hour):
    return PersonalInput(
        name=name, birth_date=birth, birth_hour=hour, birth_place="杭州", current_city="上海"
    )


def _assert_consistent(payload):
    numbers = payload["numbers"]["main"] + payload["numbers"]["special"]
    sign = payload["daily_fortune_sign"]
    avoid_tails = {int(tail) for tail in sign["avoid_tails"]}
    lucky_tails = {int(tail) for tail in sign["lucky_tails"]}
    avoid_numbers = {item["number"] for item in payload["avoid_numbers"]}
    context = (payload["game_key"], payload["fortune_mode"], numbers, sorted(avoid_tails))

    assert not {number % 10 for number in numbers} & avoid_tails, context
    assert not set(numbers) & avoid_numbers, context
    assert all(number % 10 in avoid_tails for number in avoid_numbers), context
    assert not lucky_tails & avoid_tails, context
    assert {number % 10 for number in numbers} & lucky_tails, context
    tail_map = payload["master_ritual"]["tail_map"]
    assert {entry["tail"] for entry in tail_map["avoid"]} == avoid_tails, context
    assert not {entry["tail"] for entry in tail_map["favorable"]} & avoid_tails, context


GRID = list(itertools.product(NAMES, BIRTHS, HOURS, TODAYS, MODES))


@pytest.mark.parametrize("game_key", ["ssq", "3d"])
@pytest.mark.parametrize("ai_kind", ["none", "varied"])
def test_numbers_never_contradict_avoid_and_lucky_advice(game_key, ai_kind):
    provider = VariedAiProvider() if ai_kind == "varied" else None
    engine = PredictionEngine(SyntheticHistoryRepo(), provider)
    for name, birth, hour, today, mode in GRID:
        payload = engine.predict(game_key, _personal(name, birth, hour), today=today, fortune_mode=mode)
        _assert_consistent(payload)


@pytest.mark.parametrize("game_key", sorted(set(GAME_RULES) - {"ssq", "3d"}))
def test_other_games_keep_the_same_invariant(game_key):
    engine = PredictionEngine(SyntheticHistoryRepo(), VariedAiProvider())
    for name, birth, mode in itertools.product(NAMES[:2], BIRTHS, MODES):
        payload = engine.predict(game_key, _personal(name, birth, "午"), today="2026-12-10", fortune_mode=mode)
        _assert_consistent(payload)


def test_build_tail_plan_drops_ai_lucky_tails_that_must_be_avoided():
    plan = build_tail_plan(["earth", "water"], ["metal", "wood"], extra_lucky=[7, 3, 5])

    assert plan.avoid == (1, 2, 7, 8)
    assert plan.lucky == (5, 6, 9, 0, 3)


def test_allowed_candidates_keeps_every_avoid_tail_when_enough_numbers_remain():
    allowed, avoid = allowed_candidates(range(1, 34), (1, 2, 7, 8), needed=6)

    assert avoid == (1, 2, 7, 8)
    assert all(number % 10 not in avoid for number in allowed)
    assert len(allowed) == 33 - 14  # 尾数 1/2 各 4 个，7/8 各 3 个


def test_allowed_candidates_relaxes_whole_tails_until_enough_numbers_remain():
    allowed, avoid = allowed_candidates(range(1, 7), (1, 2, 3, 4), needed=4)

    assert len(allowed) >= 4
    assert set(avoid) < {1, 2, 3, 4}
    assert all(number % 10 not in avoid for number in allowed)
    assert all(number in allowed for number in range(1, 7) if number % 10 not in avoid)


def test_allowed_candidates_drops_all_avoid_tails_when_pool_is_too_small():
    allowed, avoid = allowed_candidates([1, 2], (1, 2), needed=3)

    assert avoid == ()
    assert allowed == (1, 2)


def test_pick_with_lucky_swaps_in_best_lucky_number_when_top_has_none():
    ranked = [(11, 90.0), (13, 80.0), (23, 70.0), (15, 60.0), (25, 50.0)]

    picked = pick_with_lucky(ranked, 3, lucky=(5,))

    assert [number for number, _ in picked] == [11, 13, 15]


def test_pick_with_lucky_keeps_top_when_it_already_has_lucky_tail():
    ranked = [(15, 90.0), (13, 80.0), (23, 70.0)]

    assert pick_with_lucky(ranked, 2, lucky=(5,)) == [(15, 90.0), (13, 80.0)]


def test_ensure_lucky_position_replaces_the_cheapest_position():
    per_position = [
        [(3, 90.0), (5, 60.0)],
        [(4, 80.0), (6, 79.0)],
        [(3, 70.0), (9, 10.0)],
    ]

    picked = ensure_lucky_position(per_position, lucky=(5, 6))

    assert picked == [(3, 90.0), (6, 79.0), (3, 70.0)]


def test_engine_fallback_narrows_displayed_avoid_lists(monkeypatch):
    tiny = GameRule("tiny", "测试小盘", range(1, 7), 5, None, 0, False, None)
    monkeypatch.setitem(GAME_RULES, "tiny", tiny)
    engine = PredictionEngine(SyntheticHistoryRepo(size=0), None)

    payload = engine.predict("tiny", _personal("张三", "1990-05-17", "午"), today="2026-12-10")

    sign = payload["daily_fortune_sign"]
    assert len(sign["avoid_tails"]) < 4
    assert sign["avoid_tails"] == [entry["tail"] for entry in payload["master_ritual"]["tail_map"]["avoid"]]
    _assert_consistent(payload)


def test_tail_plan_is_immutable():
    plan = TailPlan(lucky=(1,), avoid=(2,))
    with pytest.raises(AttributeError):
        plan.lucky = (3,)  # type: ignore[misc]


def test_avoid_all_same_breaks_a_triple_at_the_cheapest_position():
    per_position = [
        [(0, 90.0), (5, 80.0)],
        [(0, 85.0), (6, 84.0)],
        [(0, 70.0), (9, 50.0)],
    ]
    picked = [ranked[0] for ranked in per_position]

    assert avoid_all_same(per_position, picked) == [(0, 90.0), (6, 84.0), (0, 70.0)]
    assert avoid_all_same(per_position, [(0, 90.0), (6, 84.0), (0, 70.0)]) == [
        (0, 90.0), (6, 84.0), (0, 70.0)
    ]


@pytest.mark.parametrize("game_key", ["3d", "pl3", "pl5"])
def test_digit_games_never_return_every_position_as_the_same_digit(game_key):
    # 只遵守宜避尾数时，可选数字少了 4 个，逐位取最高分很容易三位全同（如 000），观感像出错。
    engine = PredictionEngine(SyntheticHistoryRepo(), None)
    for name, birth, hour, today, mode in GRID:
        payload = engine.predict(game_key, _personal(name, birth, hour), today=today, fortune_mode=mode)
        assert len(set(payload["numbers"]["main"])) > 1, payload["numbers"]["main"]
