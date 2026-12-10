"""首页起盘结果：三层说明（结论卡 / 这组号码是怎么来的 / 参考资料）。

文案生成是纯函数（web/result-copy.js、web/result-explain.js），在页面里直接调用断言；
渲染行为用路由假数据走一遍真实起盘流程。
"""

from __future__ import annotations

import copy
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from lottery_luck.clock import beijing_today
from test_frontend_behavior import (  # noqa: F401  复用同一个 live server 与浏览器夹具
    _complete_3d_prediction,
    _dismiss_motion_stage,
    _fill_required_form,
    _prediction_payload_3d,
    _route_predict_payload,
    _speed_up_motion,
    browser_page,
    live_server_url,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_HINTS = ("中奖率", "中奖概率", "更容易中", "必中", "命中率", "提高中奖")
NEW_SCRIPTS = ("result-copy.js", "result-explain.js", "result-sections.js")

MODE_WEIGHTS = {
    "steady": {"personal_space": 40, "ai_fortune": 25, "draw_day_luck": 20, "history_guardrail": 15},
    "windfall": {"personal_space": 32, "ai_fortune": 28, "draw_day_luck": 30, "history_guardrail": 10},
    "guard": {"personal_space": 45, "ai_fortune": 18, "draw_day_luck": 12, "history_guardrail": 25},
}
MODE_LABELS = {"steady": "稳财号", "windfall": "偏财号", "guard": "守财号"}


def _days_ahead(days: int) -> str:
    return (beijing_today() + timedelta(days=days)).isoformat()


def _reason(number, role="主号", position="引财位", element="土"):
    return {
        "number": number,
        "role": role,
        "element_label": element,
        "position_label": position,
        "lines": [
            f"五行角色：尾数{number % 10}属{element}，在木旺生财里属于{element}财星数。",
            "入选原因：按稳财号取数，呼应财气流转，开奖日气口相合，综合财运分53。",
            f"组合位置：作为{position}，负责打开进财口，让组合有明确主线。",
        ],
    }


def _rich_payload(game="ssq", mode="steady", *, main=None, special=None, best=None, ai=False):
    """按真实 /api/predict 的字段结构造的完整结果（字段取自本地真实起盘）。"""
    main = main if main is not None else [1, 2, 6, 9, 12, 22]
    special = special if special is not None else [1]
    best = best or _days_ahead(10)
    weights = MODE_WEIGHTS[mode]
    return {
        "game_key": game,
        "fortune_mode": mode,
        "mode_profile": {
            "key": mode,
            "label": MODE_LABELS[mode],
            "tone": "稳中取财",
            "description": "优先保持个人时空、开奖日气口和数据托底的均衡，适合稳妥型合参。",
            "weights": dict(weights),
        },
        "best_draw_date": best,
        "luck_score": 51.2,
        "numbers": {"main": main, "special": special},
        "recommendation_basis": {
            "mode": "玄学主导",
            "weights": dict(weights),
            "items": [
                {"key": key, "label": key, "weight": value} for key, value in weights.items()
            ],
        },
        "ritual_summary": f"{best} 财运合参完成：AI 命理未启用，使用个人时空与开奖日气口生成推荐号。",
        "fortune_hook": {
            "headline": "你这盘不是缺财气，而是机会开得多，关键在把散财收成一条线。",
            "subline": "本命财格：木旺生财，本期按稳财号用土、水入局；宜先筛后取、用土、水落袋；忌临时追热。",
            "tags": ["本命财格 木旺生财", "模式 稳财号", "今日宜 收财", "避开 金、木过旺"],
        },
        "interpretation_layers": {
            "short_hook": "木旺生财不是缺财，而是机会开得多，关键在把散财收成一条线。",
            "long_reading": "这组按稳财号生成：先看本命财格为木旺生财，再取土、水补财气，同时避开金、木过旺。"
            "宜先筛后取、用土、水落袋；忌临时追热。最终落到01 -> 02 -> 财眼01。",
        },
        "metaphysics_profile": {
            "wealth_pattern": "木旺生财",
            "dominant_element_label": "木",
            "favorable_element_labels": "土、水",
            "avoid_element_labels": "金、木",
            "day_mode": "收",
            "day_advice": "宜先筛后取、用土、水落袋；忌临时追热。",
            "selection_rule": "先取土数定财眼，再用水数托盘；历史数据只校正热冷，不主导结果。",
            "reading": "机会感强，容易看到新入口，但财气怕散。",
        },
        "avoid_numbers": [
            {"number": 27, "element_label": "金", "reason": "尾数7属金，本期与金、木过旺相叠，先不入局。"},
            {"number": 28, "element_label": "金", "reason": "尾数8属金，本期与金、木过旺相叠，先不入局。"},
        ],
        "daily_fortune_sign": {
            "headline": "今日偏财气在正南，旺时申时，宜取 5、6、9、0 尾，避 1、2、7、8 冲。",
            "direction": "正南",
            "lucky_hour": "申时",
            "lucky_tails": [5, 6, 9, 0],
            "avoid_tails": [1, 2, 7, 8],
            "tags": ["正南财位", "旺时 申时", "尾 5、6、9、0 · 避 1、2、7、8"],
        },
        "ritual_steps": [
            {"key": "wealth_pattern", "label": "定本命财盘", "summary": "本盘先按木旺生财定主线。"},
            {"key": "fortune_direction", "label": "定今日财局", "summary": "今日偏财气落在正南。"},
            {"key": "fortune_eye", "label": "取财眼尾数", "summary": "财眼落在 01，取尾 1 收束财气。"},
            {"key": "avoid_clash", "label": "避冲煞号", "summary": "先避开 27、28，减少冲气叠加。"},
            {"key": "final_numbers", "label": "落财运号", "summary": "最终落到 01 -> 02 -> 财眼01。"},
        ],
        "master_ritual": {
            "opening": "先看命盘，再定财局；木旺生财的关键，是把土、水落成可见数字。",
            "verdict": "此盘先定木旺生财，今日收财，按稳财号起盘；宜取土、水尾数，避金、木过旺。",
            "tail_map": {
                "favorable": [{"tail": 5, "element_label": "土"}, {"tail": 9, "element_label": "水"}],
                "avoid": [{"tail": 7, "element_label": "金"}],
                "legend": "尾数1/2木，3/4火，5/6土，7/8金，9/0水。",
            },
            "steps": [
                {"key": "birth_chart", "label": "定命盘", "value": "阳历 · 辰时 · 城市方位",
                 "detail": "结合出生日期、时辰和所在城市确定本次基础盘。"},
                {"key": "wealth_pattern", "label": "排本命财格", "value": "木旺生财",
                 "detail": "机会感强，容易看到新入口，但财气怕散。 主气木，财星土，托财水。"},
                {"key": "daily_luck", "label": "定今日财局", "value": f"{best} · 正南财位 · 申时",
                 "detail": "宜先筛后取、用土、水落袋；忌临时追热。今日偏财气在正南。"},
                {"key": "tail_digits", "label": "取喜用尾数", "value": "宜 5、6、9、0 · 避 1、2、7、8",
                 "detail": "先取土数定财眼，再用水数托盘。尾数1/2木，3/4火，5/6土，7/8金，9/0水。"},
                {"key": "avoid_clash", "label": "避冲煞号", "value": "避 27、28",
                 "detail": "尾数7属金，本期与金、木过旺相叠，先不入局。"},
                {"key": "final_numbers", "label": "落财运号", "value": "01 -> 02 -> 财眼01",
                 "detail": "按稳财号收束：优先保持个人时空、开奖日气口和数据托底的均衡。"},
            ],
        },
        "credibility_chain": [
            {"title": "个人时空", "text": "出生日期、时辰和所在城市共同形成本次基础盘。", "detail": "用于确定本次取号方向。"},
            {"title": "数字尾数", "text": "推荐号尾数落在1木、2木、6土、9水，把五行角色映射到具体号码。",
             "detail": "尾数1/2木，3/4火，5/6土，7/8金，9/0水。"},
        ],
        "fortune_report": {
            "closed_loop": [],
            "daily_calendar": [
                {"draw_date": best, "label": "推荐开奖日", "day_mode": "收", "score": 100.0,
                 "advice": "宜先筛后取、用土、水落袋；忌临时追热。"},
                {"draw_date": _days_ahead(12), "label": "备选日1", "day_mode": "进", "score": 56.0,
                 "advice": "宜先筛后取、用土、水落袋；忌临时追热。"},
                {"draw_date": _days_ahead(14), "label": "备选日2", "day_mode": "守", "score": 68.0,
                 "advice": "宜先筛后取、用土、水落袋；忌临时追热。"},
            ],
        },
        "number_reasons": {
            "main": [_reason(number) for number in main],
            "special": [_reason(number, "财眼", "财眼位", "木") for number in special],
        },
        "history_basis": {"draw_count": 120, "hot_main": [6, 14, 22], "cold_main": [21, 28]},
        "personal_basis": {
            "ai_enabled": ai,
            "ai_explanation": (
                "那天木气偏旺，宜用土水收束。整体以稳为主，不必追热。"
                if ai
                else "AI 已被配置开关关闭，使用中性特征。"
            ),
            "ai_lucky_themes": ["稳中求进", "收束"] if ai else [],
            "ai_confidence": 0.6 if ai else 0,
        },
        "recent_draws": [
            {"issue": "2026067", "draw_date": "2026-06-14", "red_numbers": "04,19,27,29,30,32", "blue_number": "13"},
            {"issue": "2026066", "draw_date": "2026-06-11", "red_numbers": "05,11,21,23,24,29", "blue_number": "16"},
        ],
        "disclaimer": "本结果仅供娱乐推荐和玄学合参，不构成投注建议。",
    }


def _module(page, name: str, expression: str):
    page.wait_for_function(f"() => Boolean(window.{name})")
    return page.evaluate(
        f"(arg) => {{ const M = window.{name}; return {expression}; }}",
    )


def _call(page, name: str, fn: str, *args):
    page.wait_for_function(f"() => Boolean(window.{name})")
    return page.evaluate(
        f"(args) => window.{name}.{fn}(...args)",
        list(args),
    )


def _assert_clean_copy(texts):
    joined = "\n".join(texts)
    assert "今日" not in joined
    for marker in FORBIDDEN_HINTS:
        assert marker not in joined, marker


# ---------- 纯函数：结论卡文案 ----------


def test_term_annotation_explains_each_term_once_and_skips_lookalikes(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    result = _call(
        browser_page,
        "LotteryResultCopy",
        "annotateTexts",
        ["当天正南财位更合，本命财格是木旺生财。", "引财位负责开口；财位与本命财格再次出现。", "财眼位收束，财眼01。"],
    )
    first, second, third = result
    assert first == (
        "当天正南财位（当天对你有利的方位）更合，"
        "本命财格（按生辰五行归纳的求财类型）是木旺生财。"
    )
    # 只在首次出现时解释；「引财位」「财眼位」是号码位置名，不是方位/关键号。
    assert second == "引财位负责开口；财位与本命财格再次出现。"
    assert third.startswith("财眼位收束，财眼（")
    glossary = _module(browser_page, "LotteryResultCopy", "M.GLOSSARY.map((t) => t.term)")
    for term in ("本命财格", "财位", "旺时", "气口", "冲煞", "财眼", "合参", "喜用", "五行"):
        assert term in glossary


def test_annotation_and_wording_do_not_mutate_inputs(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    same = browser_page.evaluate(
        """() => {
          const input = Object.freeze(["今日偏财气在正南，财位已定。"]);
          const out = window.LotteryResultCopy.annotateTexts(input);
          return { input: input[0], out: out[0], fixed: window.LotteryResultCopy.fixDayWording(input[0]) };
        }"""
    )
    assert same["input"] == "今日偏财气在正南，财位已定。"
    assert same["fixed"] == "当天偏财气在正南，财位已定。"
    assert "今日" not in same["out"]


@pytest.mark.parametrize(
    ("game", "mode", "issue", "expected"),
    [
        ("ssq", "steady", "", "按你的生辰，为 12 月 22 日这期双色球挑的一组号码（稳财号：几种依据均衡取数）。"),
        ("dlt", "windfall", "", "按你的生辰，为 12 月 22 日这期大乐透挑的一组号码（偏财号：更看重开奖日运势，变化更大）。"),
        ("3d", "guard", "2026337", "按你的生辰，为 12 月 22 日（第 2026337 期）这期福彩3D挑的一组号码（守财号：更看重生辰和历史数据，偏保守）。"),
    ],
)
def test_verdict_says_what_the_numbers_are(live_server_url, browser_page, game, mode, issue, expected):
    browser_page.goto(live_server_url)
    payload = {"game_key": game, "fortune_mode": mode, "mode_profile": {"label": MODE_LABELS[mode]},
               "best_draw_date": "2026-12-22", "target_issue": issue}
    labels = {"ssq": "双色球", "dlt": "大乐透", "3d": "福彩3D"}
    assert _call(browser_page, "LotteryResultCopy", "verdictWhat", payload, labels[game]) == expected


def test_verdict_what_degrades_without_date_or_mode(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    text = _call(browser_page, "LotteryResultCopy", "verdictWhat", {"game_key": "kl8"}, "快乐8")
    assert text == "按你的生辰，为推荐开奖日这期快乐8挑的一组号码。"


def test_verdict_day_prefers_ai_then_headline_then_fallback(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    with_ai = _call(browser_page, "LotteryResultCopy", "verdictDay", _rich_payload(ai=True))
    assert with_ai["headline"] == "那天木气偏旺，宜用土水收束。"
    assert with_ai["source"] == "ai"

    without_ai = _call(browser_page, "LotteryResultCopy", "verdictDay", _rich_payload(ai=False))
    assert without_ai["headline"].startswith("你这盘不是缺财气")
    assert without_ai["source"] == "headline"
    assert "AI 已被配置开关关闭" not in json.dumps(without_ai, ensure_ascii=False)
    assert without_ai["pattern"] == "你的本命财格是「木旺生财」：机会感强，容易看到新入口，但财气怕散。"

    only_short = _rich_payload()
    only_short["fortune_hook"] = {}
    short = _call(browser_page, "LotteryResultCopy", "verdictDay", only_short)
    assert short["headline"].startswith("木旺生财不是缺财")

    bare = _call(browser_page, "LotteryResultCopy", "verdictDay", {"numbers": {"main": [1]}})
    assert bare["headline"] == "这一天是未来 15 天的开奖日里与你生辰最合的一天。"
    assert bare["pattern"] == ""


def test_usage_tips_are_sentences_not_key_values(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    tips = _call(browser_page, "LotteryResultCopy", "usageTips", _rich_payload())
    assert tips == [
        "当天下午 3–5 点（申时）更合，可参考这个时段。",
        "当天朝正南方向更合，可参考这个方位。",
        "想自己加选或换号时，尾数可参考 5、6、9、0，少选 1、2、7、8。",
        "换号时可先避开 27、28。",
        "那天适合「收」：先筛选、再定号，不追临时冒出来的热号。",
    ]
    for tip in tips:
        assert "：东" not in tip and "财位：" not in tip and "旺时：" not in tip
    _assert_clean_copy(tips)


def test_usage_tips_for_digit_games_and_missing_fields(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    payload = _rich_payload("3d", main=[2, 1, 1], special=[])
    payload["avoid_numbers"] = [{"number": 7}, {"number": 8}]
    payload["daily_fortune_sign"]["lucky_hour"] = "子时"
    tips = _call(browser_page, "LotteryResultCopy", "usageTips", payload)
    assert tips[0] == "当天夜里 11 点到凌晨 1 点（子时）更合，可参考这个时段。"
    assert "想自己换号时，数字可参考 5、6、9、0，少选 1、2、7、8。" in tips
    assert "换号时可先避开数字 7、8。" in tips

    assert _call(browser_page, "LotteryResultCopy", "usageTips", {}) == []
    odd = {"daily_fortune_sign": {"lucky_hour": "待定", "direction": "--", "lucky_tails": ["x", 12]},
           "metaphysics_profile": {"day_mode": "?", "day_advice": "宜守财；忌今日追热。"}}
    assert _call(browser_page, "LotteryResultCopy", "usageTips", odd) == ["那天的宜忌：宜守财；忌当天追热。"]


# ---------- 纯函数：第二、三层 ----------


@pytest.mark.parametrize("mode", ["steady", "windfall", "guard"])
def test_source_shares_follow_the_payload_weights(live_server_url, browser_page, mode):
    browser_page.goto(live_server_url)
    shares = _call(browser_page, "LotteryResultExplain", "sourceShares", _rich_payload(mode=mode))
    assert [item["label"] for item in shares] == ["个人生辰", "AI 解读", "开奖日运势", "历史数据"]
    assert [item["percent"] for item in shares] == list(MODE_WEIGHTS[mode].values())
    assert "未启用" in shares[1]["note"]


def test_source_shares_fallbacks_and_ai_note(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    payload = _rich_payload(ai=True)
    payload["mode_profile"] = {"label": "稳财号"}
    shares = _call(browser_page, "LotteryResultExplain", "sourceShares", payload)
    assert [item["percent"] for item in shares] == [40, 25, 20, 15]
    assert "那天木气偏旺" in shares[1]["note"]
    assert "稳中求进" in shares[1]["note"]

    configured = _rich_payload()
    configured["mode_profile"]["weights"] = {"personal_space": 1, "ai_fortune": 1, "draw_day_luck": 1, "history_guardrail": 1}
    assert [s["percent"] for s in _call(browser_page, "LotteryResultExplain", "sourceShares", configured)] == [25] * 4

    assert _call(browser_page, "LotteryResultExplain", "sourceShares", {"numbers": {}}) == []


def test_plan_steps_are_plain_and_keep_backend_details(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    steps = _call(browser_page, "LotteryResultExplain", "planSteps", _rich_payload())
    assert [step["title"] for step in steps] == [
        "算你的生辰底盘", "看开奖日运势", "选合适的尾数", "排除相冲的号", "定下这组号",
    ]
    assert steps[1]["summary"] == "当天偏财气落在正南。"
    flat = json.dumps(steps, ensure_ascii=False)
    assert "阳历 · 辰时 · 城市方位" in flat
    assert "推荐号尾数落在1木、2木、6土、9水" in flat
    assert "27：尾数7属金" in flat
    assert "今日" not in flat

    only_ritual = _rich_payload()
    only_ritual["master_ritual"] = None
    assert len(_call(browser_page, "LotteryResultExplain", "planSteps", only_ritual)) == 5
    assert _call(browser_page, "LotteryResultExplain", "planSteps", {}) == []


def test_calendar_rows_mark_recommended_day_without_day_score(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    payload = _rich_payload(best="2026-12-22")
    payload["fortune_report"]["daily_calendar"][0]["label"] = "最佳开奖日"
    rows = _call(browser_page, "LotteryResultExplain", "calendarRows", payload)
    assert rows[0]["tag"] == "推荐"
    assert rows[0]["isBest"] is True
    assert rows[0]["date"] == "12月22日 周二"
    assert [row["tag"] for row in rows[1:]] == ["备选", "备选"]
    assert not re.search(r"日运\s*\d", json.dumps(rows, ensure_ascii=False))
    assert rows[1]["mode"].startswith("宜进")


def test_layer_summaries_count_what_is_inside(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    model = _call(browser_page, "LotteryResultExplain", "buildResultModel", _rich_payload(), {"gameLabel": "双色球"})
    assert model["how"]["meta"] == "4 个来源 · 5 步 · 7 个号码的理由"
    assert model["reference"]["meta"] == "热号冷号 · 最近 2 期开奖 · 未来 3 个开奖日 · 我的记录"
    empty = _call(browser_page, "LotteryResultExplain", "buildResultModel", {"numbers": {"main": [1]}}, {"gameLabel": "双色球"})
    assert empty["how"]["meta"] == ""
    assert empty["reference"]["meta"] == "我的记录"


def test_model_terms_are_explained_on_first_use(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    model = _call(browser_page, "LotteryResultExplain", "buildResultModel", _rich_payload(), {"gameLabel": "双色球"})
    flat = json.dumps(model, ensure_ascii=False)
    assert flat.count("本命财格（按生辰五行归纳的求财类型）") == 1
    assert "今日" not in flat
    for marker in FORBIDDEN_HINTS:
        assert marker not in flat


# ---------- 渲染行为 ----------


def _run_prediction(page, base_url, payload, game="ssq"):
    _route_predict_payload(page, base_url, payload)
    page.goto(base_url)
    page.evaluate("() => localStorage.clear()")
    page.reload()
    page.wait_for_function("() => !document.querySelector('#submitButton').disabled")
    _speed_up_motion(page)
    page.locator(f'button[data-game="{game}"]').click()
    _fill_required_form(page)
    page.locator("#submitButton").click()
    page.wait_for_function(
        "() => !document.querySelector('#submitButton').disabled"
        " && !document.querySelector('#predictionResults').hidden",
        timeout=8000,
    )
    _dismiss_motion_stage(page)


def test_result_shows_verdict_first_and_folds_the_rest(live_server_url, browser_page):
    page = browser_page
    _run_prediction(page, live_server_url, _rich_payload(best="2026-12-22"))

    order = page.evaluate(
        """() => Array.from(document.querySelectorAll('#predictionResults > *'))
            .filter((n) => n.checkVisibility()).map((n) => n.id || n.className)"""
    )
    # 结论卡移到了号码区与表单之间（#resultLead），结果区本身只剩两个折叠层。
    assert order == ["howDetails", "referenceDetails"]
    assert page.locator("#resultLead > #resultVerdict").is_visible()
    assert page.locator("#howDetails").evaluate("d => d.tagName === 'DETAILS' && !d.open")
    assert page.locator("#referenceDetails").evaluate("d => d.tagName === 'DETAILS' && !d.open")
    assert page.locator("#howDetails > summary").inner_text().endswith("4 个来源 · 5 步 · 7 个号码的理由")
    assert "这组号码是怎么来的" in page.locator("#howDetails > summary").inner_text()

    verdict = page.locator("#resultVerdict").inner_text()
    assert "按你的生辰，为 12 月 22 日这期双色球挑的一组号码（稳财号" in verdict
    assert "你这盘不是缺财气" in verdict
    assert "当天下午 3–5 点（申时）更合" in verdict
    results_text = page.locator("#resultLead").text_content() + page.locator("#predictionResults").text_content()
    _assert_clean_copy([results_text])
    assert not re.search(r"日运\s*\d", results_text)
    assert "本次暂无" not in results_text
    assert page.locator(".fortune-ritual-panel").is_hidden()


def test_folded_layers_open_by_keyboard_and_show_dynamic_weights(live_server_url, browser_page):
    page = browser_page
    _run_prediction(page, live_server_url, _rich_payload(mode="windfall"))
    page.locator("#howDetails > summary").focus()
    page.keyboard.press("Enter")
    assert page.locator("#howDetails").evaluate("d => d.open")
    sources = page.locator("#sourceList").inner_text()
    assert "个人生辰" in sources and "32%" in sources and "30%" in sources
    assert "40%" not in sources
    assert page.locator("#sourceBar > span").count() == 4
    assert page.locator("#howSteps > li").count() == 5
    assert page.locator("#numberReasons > li").count() == 7
    assert "定下这组号" in page.locator("#howSteps").inner_text()

    page.locator("#referenceDetails > summary").click()
    calendar = page.locator("#dailyFortuneCalendar").inner_text()
    assert "推荐" in calendar and not re.search(r"日运\s*\d", calendar)
    assert "2026067" in page.locator("#recentDraws").inner_text()
    assert page.locator("#profileBook").inner_text().strip() != ""


def test_ritual_progress_shows_while_running_then_folds_into_layer_two(live_server_url, browser_page):
    page = browser_page
    _route_predict_payload(page, live_server_url, _rich_payload())
    page.goto(live_server_url)
    page.wait_for_function("() => !document.querySelector('#submitButton').disabled")
    _speed_up_motion(page, gated=True)
    _fill_required_form(page)
    page.locator("#submitButton").click()
    page.wait_for_function("() => window.__motionResolveStarted === true")
    assert page.locator(".fortune-ritual-panel").is_visible()
    assert page.locator("#resultVerdict").is_hidden()
    page.evaluate("() => window.__releaseMotionResolve()")
    page.wait_for_function("() => !document.querySelector('#submitButton').disabled")
    assert page.locator(".fortune-ritual-panel").is_hidden()
    assert page.locator("#resultVerdict").is_visible()


def test_missing_fields_leave_no_empty_cards(live_server_url, browser_page):
    page = browser_page
    payload = {
        "game_key": "ssq",
        "best_draw_date": _days_ahead(4),
        "luck_score": 55,
        "numbers": {"main": [3, 8, 12, 19, 25, 31], "special": [7]},
        "recent_draws": [],
    }
    _run_prediction(page, live_server_url, payload)
    assert page.locator("#resultVerdict").is_visible()
    assert page.locator("#verdictUseBlock").is_hidden()
    assert page.locator("#howDetails").is_hidden()
    page.locator("#referenceDetails > summary").click()
    for block in ("#refHotColdBlock", "#refDrawsBlock", "#refCalendarBlock"):
        assert page.locator(block).is_hidden(), block
    text = page.locator("#predictionResults").text_content()
    assert "本次暂无" not in text and "--" not in page.locator("#resultVerdict").inner_text()


def test_3d_keeps_plan_actions_and_uses_digit_wording(live_server_url, browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 844})
    payload = _prediction_payload_3d(best_draw_date=_days_ahead(3))
    rich = _rich_payload("3d", main=[1, 2, 3], special=[], best=payload["best_draw_date"])
    merged = {**rich, **{k: payload[k] for k in ("target_issue", "target_draw_date", "data_freshness", "number_metrics")}}
    _complete_3d_prediction(page, live_server_url, merged)
    assert page.locator("#predictionActions").is_visible()
    assert page.locator("#savePlanButton").is_enabled()
    verdict = page.locator("#resultVerdict").inner_text()
    assert "（第 2026194 期）这期福彩3D" in verdict
    assert "想自己换号时，数字可参考" in verdict
    page.evaluate("() => document.querySelectorAll('#predictionResults details').forEach((d) => { d.open = true; })")
    assert page.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def test_switching_games_clears_all_three_layers(live_server_url, browser_page):
    page = browser_page
    _run_prediction(page, live_server_url, _rich_payload())
    page.locator('button[data-game="dlt"]').click()
    snapshot = page.evaluate(
        """() => ({
          hidden: document.querySelector('#predictionResults').hidden,
          verdict: document.querySelector('#verdictWhat').textContent,
          use: document.querySelector('#verdictUse').children.length,
          steps: document.querySelector('#howSteps').children.length,
          reasons: document.querySelector('#numberReasons').children.length,
          sources: document.querySelector('#sourceList').children.length,
          draws: document.querySelector('#recentDraws').children.length,
          calendar: document.querySelector('#dailyFortuneCalendar').children.length,
          hot: document.querySelector('#historyHotText').textContent,
        })"""
    )
    assert snapshot == {
        "hidden": True, "verdict": "", "use": 0, "steps": 0, "reasons": 0,
        "sources": 0, "draws": 0, "calendar": 0, "hot": "",
    }


def test_new_layers_fit_a_390px_phone_when_open(live_server_url, browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 844})
    _run_prediction(page, live_server_url, _rich_payload(ai=True))
    page.evaluate("() => document.querySelectorAll('#predictionResults details').forEach((d) => { d.open = true; })")
    layout = page.evaluate(
        """() => {
          const width = document.documentElement.clientWidth;
          const nodes = document.querySelectorAll('#predictionResults *');
          const outside = Array.from(nodes).filter((n) => {
            if (!n.checkVisibility()) return false;
            const r = n.getBoundingClientRect();
            return r.width > 0 && (r.left < -0.5 || r.right > width + 0.5);
          }).map((n) => n.id || n.className || n.tagName);
          return { overflow: document.documentElement.scrollWidth - width, outside };
        }"""
    )
    assert layout == {"overflow": 0, "outside": []}


# ---------- 静态约束 ----------


def test_new_scripts_are_loaded_before_app_and_never_use_inner_html():
    html = (PROJECT_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for name in NEW_SCRIPTS:
        source = (PROJECT_ROOT / "web" / name).read_text(encoding="utf-8")
        assert "innerHTML" not in source and "insertAdjacentHTML" not in source, name
        assert f"./{name}?v=" in html
        assert html.index(f"./{name}?v=") < html.index("./app.js?v=")
    assert "./result-sections.css?v=" in html


def test_home_html_has_no_stale_today_wording_or_old_sections():
    html = (PROJECT_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert html.count("今日") == 1  # 仅未起盘时的标题「今日财运号」
    for marker in ('id="masterRitual"', 'id="credibilityChain"', 'id="interpretationLayers"',
                   'id="dailyFortuneSign"', 'class="formula-strip"', "日运 "):
        assert marker not in html
    assert '<details class="result-layer" id="howDetails"' in html
    assert '<details class="result-layer" id="referenceDetails"' in html


def test_frontend_public_copy_matches_web():
    for name in (*NEW_SCRIPTS, "result-sections.css", "index.html", "app.js"):
        web = (PROJECT_ROOT / "web" / name).read_bytes()
        public = (PROJECT_ROOT / "frontend" / "public" / name).read_bytes()
        assert web == public, name


def test_fixture_payload_is_not_mutated_by_rendering(live_server_url, browser_page):
    payload = _rich_payload()
    snapshot = copy.deepcopy(payload)
    browser_page.goto(live_server_url)
    same = browser_page.evaluate(
        """(payload) => {
          const frozen = JSON.parse(JSON.stringify(payload));
          const deepFreeze = (o) => { Object.values(o).forEach((v) => v && typeof v === 'object' && deepFreeze(v)); return Object.freeze(o); };
          deepFreeze(frozen);
          window.LotteryResultExplain.buildResultModel(frozen, { gameLabel: '双色球' });
          return JSON.stringify(frozen) === JSON.stringify(payload);
        }""",
        payload,
    )
    assert same is True
    assert payload == snapshot
