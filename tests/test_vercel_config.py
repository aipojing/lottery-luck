"""Vercel Hobby 套餐：每个 cron 每天最多一次，触发时间只精确到小时内。"""

from __future__ import annotations

import json
from pathlib import Path

VERCEL_JSON = Path(__file__).resolve().parents[1] / "vercel.json"


def _crons() -> list[dict[str, str]]:
    return json.loads(VERCEL_JSON.read_text(encoding="utf-8"))["crons"]


def _fields(schedule: str) -> list[str]:
    fields = schedule.split()
    assert len(fields) == 5, schedule
    return fields


def test_every_cron_runs_at_most_once_a_day():
    for cron in _crons():
        minute, hour, day, month, weekday = _fields(cron["schedule"])
        assert minute.isdigit() and hour.isdigit(), cron
        assert (day, month, weekday) == ("*", "*", "*"), cron


def test_payment_reconcile_runs_daily():
    schedules = [cron["schedule"] for cron in _crons() if cron["path"] == "/api/cron/reconcile-payments"]
    assert schedules == ["0 20 * * *"]


def test_crawl_runs_fall_in_different_hours():
    hours = [_fields(cron["schedule"])[1] for cron in _crons() if cron["path"] == "/api/cron/crawl"]
    assert len(hours) == 2
    assert len(set(hours)) == len(hours)
