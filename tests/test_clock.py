from datetime import datetime, timezone

from lottery_luck.clock import beijing_today


def test_beijing_today_is_the_next_calendar_day_after_utc_1600():
    moment = datetime(2026, 12, 9, 16, 30, tzinfo=timezone.utc)

    assert beijing_today(moment).isoformat() == "2026-12-10"


def test_beijing_today_at_utc_1530_is_still_the_same_calendar_day():
    moment = datetime(2026, 12, 9, 15, 30, tzinfo=timezone.utc)

    assert beijing_today(moment).isoformat() == "2026-12-09"
