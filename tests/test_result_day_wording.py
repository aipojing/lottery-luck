"""号码是为未来某个开奖日挑的：后端源文案与结果详情页都不能再说「今日」。"""

from __future__ import annotations

import json

import pytest

from lottery_luck.ai_features import _system_prompt
from lottery_luck.personal import PersonalInput
from lottery_luck.predictor import PredictionEngine
from test_frontend_behavior import (  # noqa: F401  复用同一个 live server 与浏览器夹具
    browser_page,
    live_server_url,
)
from test_predictor import EmptyRepo, FakeAiProvider


def _personal() -> PersonalInput:
    return PersonalInput(
        name="张三", birth_date="1990-05-17", birth_hour="午", birth_place="杭州", current_city="上海"
    )


@pytest.mark.parametrize("game_key", ["ssq", "3d", "dlt", "kl8"])
@pytest.mark.parametrize("mode", ["steady", "windfall", "guard"])
def test_prediction_copy_never_says_today(game_key, mode):
    payload = PredictionEngine(EmptyRepo(), FakeAiProvider()).predict(
        game_key, _personal(), today="2026-12-10", fortune_mode=mode
    )

    flat = json.dumps(payload, ensure_ascii=False)
    assert "今日" not in flat
    assert "开奖日" in payload["daily_fortune_sign"]["headline"]
    assert any(tag.startswith("开奖日宜") for tag in payload["fortune_hook"]["tags"])


def test_ai_prompt_asks_for_draw_day_wording():
    prompt = _system_prompt()

    assert "今日" in prompt and "开奖日" in prompt
    assert "不要" in prompt


def _detail_record():
    return {
        "id": "day-wording",
        "created_at": "2026-12-10T08:00:00.000Z",
        "game_key": "ssq",
        "game_label": "双色球",
        "mode_label": "稳财号",
        "input_summary": "阳历1990年 · 午时 · 上海",
        "main_numbers": [3, 5, 6, 9, 10, 13],
        "special_numbers": [5],
        "number_text": "03 05 06 09 10 13 05",
        "daily_fortune_sign": {
            "headline": "今日偏财气在东南，旺时未时，宜取 5、6 尾，避 1、2 冲。",
            "direction": "东南",
            "lucky_hour": "未时",
            "lucky_tails": [5, 6],
            "avoid_tails": [1, 2],
            "tags": ["东南财位", "旺时 未时"],
        },
        "master_ritual": {
            "opening": "先看命盘，再定财局。",
            "verdict": "此盘先定火旺财浮，今日守财，按稳财号起盘。",
            "tail_map": {"favorable": [], "avoid": [], "legend": ""},
            "steps": [
                {"key": "daily_luck", "label": "定今日财局", "value": "2026-12-12 · 东南财位 · 未时",
                 "detail": "宜守财。今日偏财气在东南。"},
            ],
        },
        "review": {"status": "pending", "summary": "等待开奖数据更新后复盘。"},
    }


def test_result_detail_page_uses_draw_day_wording(live_server_url, browser_page):
    browser_page.add_init_script(
        "localStorage.setItem('lotteryLuck.fortuneHistory.v1', "
        f"{json.dumps(json.dumps([_detail_record()], ensure_ascii=False))});"
    )

    browser_page.goto(f"{live_server_url}/result.html?id=day-wording")
    browser_page.wait_for_function(
        "() => document.querySelector('#resultMasterRitual').textContent.includes('火旺财浮')",
        timeout=5000,
    )

    page_text = browser_page.locator("#resultDetail").inner_text()
    assert "今日" not in page_text
    assert "开奖日财签" in browser_page.locator("#resultLoop").inner_text()
    assert "当天偏财气在东南" in page_text


def test_result_detail_sign_without_headline_uses_draw_day_prefix(live_server_url, browser_page):
    record = _detail_record()
    record["daily_fortune_sign"] = {**record["daily_fortune_sign"], "headline": ""}
    browser_page.add_init_script(
        "localStorage.setItem('lotteryLuck.fortuneHistory.v1', "
        f"{json.dumps(json.dumps([record], ensure_ascii=False))});"
    )

    browser_page.goto(f"{live_server_url}/result.html?id=day-wording")
    browser_page.wait_for_function(
        "() => document.querySelector('#resultLoop').textContent.includes('开奖日财签')",
        timeout=5000,
    )

    loop_text = browser_page.locator("#resultLoop").inner_text()
    assert "开奖日财位东南" in loop_text
    assert "今日" not in loop_text


def test_result_page_loads_the_current_result_script_version():
    from fastapi.testclient import TestClient

    from lottery_luck.api import app

    html = TestClient(app).get("/result.html").text

    assert "./result.js?v=20261210-day-wording" in html
