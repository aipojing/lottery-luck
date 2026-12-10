"""推荐开奖日只在未来 15 个自然日的开奖日里挑。"""

from datetime import date, timedelta

import pytest

from lottery_luck.personal import PersonalInput
from lottery_luck.predictor import PredictionEngine
from lottery_luck.rules import DRAW_DATE_WINDOW_DAYS, candidate_draw_dates

WINDOW_DAYS = 15
NAMES = ("张三", "李四", "王五", "赵六", "陈七", "刘八", "周九", "吴十", "郑一", "孙二")


class EmptyRepo:
    def all_draws(self, game_key):
        return []

    def recent_draws(self, game_key, limit=100):
        return []

    def list_games(self):
        return []


def _personal(name: str) -> PersonalInput:
    return PersonalInput(
        name=name,
        birth_date="1990-05-17",
        birth_hour="午",
        birth_place="杭州",
        current_city="上海",
    )


def _days_between(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def test_window_is_fifteen_calendar_days():
    assert DRAW_DATE_WINDOW_DAYS == WINDOW_DAYS
    dates = candidate_draw_dates("3d", "2026-12-10", DRAW_DATE_WINDOW_DAYS)
    assert dates[0].isoformat() == "2026-12-10"
    assert dates[-1].isoformat() == "2026-12-24"
    assert len(dates) == 15


@pytest.mark.parametrize("game_key", ["ssq", "dlt", "3d", "pl3", "kl8"])
def test_best_draw_date_stays_inside_fifteen_days(game_key):
    today = "2026-12-10"
    engine = PredictionEngine(EmptyRepo(), ai_provider=None)
    for name in NAMES:
        payload = engine.predict(game_key, _personal(name), today=today)
        offset = _days_between(today, payload["best_draw_date"])
        assert 0 <= offset < WINDOW_DAYS, (name, payload["best_draw_date"])


@pytest.mark.parametrize("game_key", ["ssq", "dlt", "qlc"])
@pytest.mark.parametrize("today", ["2026-12-10", "2026-02-12", "2026-02-14"])
def test_sparse_games_always_have_candidates_and_calendar(game_key, today):
    """每周只开 2-3 期、还碰上春节停售，15 天内也要有开奖日可推荐。"""
    candidates = candidate_draw_dates(game_key, today, DRAW_DATE_WINDOW_DAYS)
    assert candidates

    payload = PredictionEngine(EmptyRepo(), ai_provider=None).predict(
        game_key, _personal("张三"), today=today
    )
    assert payload["best_draw_date"] in {day.isoformat() for day in candidates}

    calendar = payload["fortune_report"]["daily_calendar"]
    assert calendar[0]["draw_date"] == payload["best_draw_date"]
    assert calendar[0]["label"] == "推荐开奖日"
    dates = [row["draw_date"] for row in calendar]
    assert len(dates) == len(set(dates))
    assert dates == sorted(dates)
    last_allowed = date.fromisoformat(payload["best_draw_date"]) + timedelta(
        days=WINDOW_DAYS - 1
    )
    assert all(date.fromisoformat(day) <= last_allowed for day in dates)
