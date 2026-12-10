"""首页结果区：推荐开奖日与财运指数要让第一次看到的人一眼看懂。"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from lottery_luck.clock import beijing_today
from test_frontend_behavior import (  # noqa: F401  复用同一个 live server 与浏览器夹具
    _complete_3d_prediction,
    _dismiss_motion_stage,
    _fill_required_form,
    _prediction_payload,
    _prediction_payload_3d,
    _route_predict_payload,
    _speed_up_motion,
    browser_page,
    live_server_url,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ORACLE_COPY_URL = "./oracle-copy.js?v=20261210-oracle"
FORBIDDEN_HINTS = ("中奖概率", "更容易中", "必中", "命中率")


def _days_ahead(days: int) -> str:
    return (beijing_today() + timedelta(days=days)).isoformat()


def _oracle(page, expression: str):
    page.wait_for_function("() => Boolean(window.LotteryOracleCopy)")
    return page.evaluate(f"() => {{ const C = window.LotteryOracleCopy; return {expression}; }}")


def _run_ssq_prediction(page, base_url, *, luck_score=43.4, days=5, calendar=None):
    payload = _prediction_payload("ssq", [3, 8, 12, 19, 25, 31], [7])
    payload["best_draw_date"] = _days_ahead(days)
    payload["luck_score"] = luck_score
    if calendar is not None:
        payload["fortune_report"] = {"closed_loop": [], "daily_calendar": calendar}
    _route_predict_payload(page, base_url, payload)
    page.goto(base_url)
    page.evaluate("() => localStorage.clear()")
    page.reload()
    page.wait_for_function("() => !document.querySelector('#submitButton').disabled")
    _speed_up_motion(page)
    page.locator('button[data-game="ssq"]').click()
    _fill_required_form(page)
    page.locator("#submitButton").click()
    page.wait_for_function(
        "() => !document.querySelector('.oracle-board').classList.contains('is-idle')",
        timeout=5000,
    )
    _dismiss_motion_stage(page)
    return payload


def _text(page, selector: str) -> str:
    return page.locator(selector).inner_text().strip()


def test_score_tiers_follow_the_real_score_distribution(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    tiers = _oracle(
        browser_page,
        "[0, 43.4, 51.4, 51.5, 57, 63.4, 63.5, 80, 100].map((s) => C.scoreTier(s))",
    )
    assert tiers == ["平", "平", "平", "较旺", "较旺", "较旺", "旺", "旺", "旺"]
    assert _oracle(browser_page, "[undefined, null, '', 'abc', -1, 101, NaN].map((s) => C.scoreTier(s))") == [
        "", "", "", "", "", "", ""
    ]
    assert _oracle(browser_page, "C.formatScore(43.4)") == {"value": "43", "max": "/ 100", "tier": "平"}
    assert _oracle(browser_page, "C.formatScore(undefined)") is None
    assert _oracle(browser_page, "C.scoreSummary(60.3)") == "60/100 · 较旺"
    assert _oracle(browser_page, "C.scoreSummary('')") == "--"


def test_draw_date_meta_shows_game_issue_and_days_without_inventing(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    assert _oracle(browser_page, "C.beijingTodayIso(new Date('2026-12-09T16:30:00Z'))") == "2026-12-10"
    assert _oracle(browser_page, "C.beijingTodayIso(new Date('2026-12-09T15:30:00Z'))") == "2026-12-09"
    assert _oracle(browser_page, "C.daysFromToday('2026-12-27', '2026-12-10')") == 17
    assert _oracle(browser_page, "[0, 1, 2, 17, -1, null].map((d) => C.relativeDayLabel(d))") == [
        "今天", "明天", "后天", "17 天后", "", ""
    ]
    assert _oracle(
        browser_page,
        "C.drawDateMeta({ gameLabel: '双色球', bestDrawDate: '2026-12-27', todayIso: '2026-12-10' })",
    ) == "双色球 · 17 天后"
    assert _oracle(
        browser_page,
        "C.drawDateMeta({ gameLabel: '福彩3D', targetIssue: '2026155', bestDrawDate: '2026-12-13', todayIso: '2026-12-10' })",
    ) == "福彩3D · 第 2026155 期 · 3 天后"
    assert _oracle(
        browser_page,
        "C.drawDateMeta({ gameLabel: '双色球', bestDrawDate: '2026-06-18', todayIso: '2026-12-10' })",
    ) == "双色球"
    assert _oracle(browser_page, "C.latestIssueText('2026141')") == "已开奖至第 2026141 期"
    assert _oracle(browser_page, "['--', '', null].map((v) => C.latestIssueText(v))") == ["", "", ""]


def test_copy_explains_date_and_score_without_promising_wins(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    copy = _oracle(browser_page, "C.COPY")
    assert copy["titleIdle"] == "今日财运号"
    assert copy["titleResult"] == "你的财运号"
    assert copy["dateLabel"] == "推荐开奖日"
    assert "15 天" in copy["dateHint"]
    assert "生辰" in copy["dateHint"]
    assert copy["scoreLabel"] == "财运指数"
    assert "仅供娱乐" in copy["scoreHint"]
    assert "越高越合" in copy["scoreHint"]
    for text in copy.values():
        for marker in FORBIDDEN_HINTS:
            assert marker not in text


def test_result_header_reads_as_recommended_date_and_scored_index(live_server_url, browser_page):
    payload = _run_ssq_prediction(browser_page, live_server_url, luck_score=43.4, days=5)
    page = browser_page

    assert _text(page, ".oracle-title-line h1") == "你的财运号"
    assert _text(page, "#bestDateLabel") == "推荐开奖日"
    assert page.locator("#bestDateLabel").is_visible()
    month, day = int(payload["best_draw_date"][5:7]), int(payload["best_draw_date"][8:10])
    assert _text(page, "#bestDate").startswith(f"{month}月{day}日")
    assert _text(page, "#bestDateMeta") == "双色球 · 5 天后"
    assert _text(page, "#bestDateHint") == "未来 15 天的开奖日里，这一天与你的生辰最合"
    assert _text(page, "#latestIssue").startswith("已开奖至第 ")
    assert _text(page, "#luckScore") == "43"
    assert _text(page, "#luckScoreMax") == "/ 100"
    assert _text(page, "#luckScoreTier") == "平"
    assert page.locator("#luckScoreHint").is_visible()
    assert "仅供娱乐" in _text(page, "#luckScoreHint")

    board_text = page.locator(".oracle-copy").inner_text()
    for marker in ("未来30天", "最新期号", "今日财运号", *FORBIDDEN_HINTS):
        assert marker not in board_text
    # 解释必须是真实文本，而不是只放在 title 属性里。
    assert page.locator(".oracle-copy [title]").count() == 0


def test_3d_result_shows_target_issue_and_latest_drawn_issue(live_server_url, browser_page):
    best = _days_ahead(3)
    _complete_3d_prediction(browser_page, live_server_url, _prediction_payload_3d(best_draw_date=best))

    assert _text(browser_page, "#bestDateMeta") == "福彩3D · 第 2026194 期 · 3 天后"
    assert _text(browser_page, "#latestIssue") == "已开奖至第 2026193 期"


def test_idle_board_has_no_empty_score_or_orphan_labels(live_server_url, browser_page):
    page = browser_page
    page.goto(live_server_url)
    page.evaluate("() => localStorage.clear()")
    page.reload()
    page.wait_for_function("() => Boolean(window.LotteryOracleCopy)")

    assert _text(page, ".oracle-title-line h1") == "今日财运号"
    assert _text(page, "#bestDate") == "输入生辰，起一盘属于你的号码"
    for selector in (
        "#bestDateLabel",
        "#bestDateMeta",
        "#bestDateHint",
        "#latestIssue",
        ".score-label",
        "#luckScoreMax",
        "#luckScoreTier",
        "#luckScoreHint",
    ):
        assert page.locator(selector).is_hidden(), selector
    visible = page.locator(".oracle-copy").inner_text()
    assert "/ 100" not in visible
    assert "推荐开奖日" not in visible


def test_result_header_fits_a_390px_phone_without_wrapping(live_server_url, browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 844})
    _run_ssq_prediction(page, live_server_url, luck_score=66.2, days=12)

    layout = page.evaluate(
        """
        () => {
          const rect = (s) => document.querySelector(s).getBoundingClientRect();
          const lineCount = (s) => {
            const node = document.querySelector(s);
            const lh = parseFloat(getComputedStyle(node).lineHeight) || node.getBoundingClientRect().height;
            return Math.round(node.getBoundingClientRect().height / lh);
          };
          const width = document.documentElement.clientWidth;
          const inside = (s) => rect(s).left >= 0 && rect(s).right <= width;
          const value = rect("#luckScore");
          const max = rect("#luckScoreMax");
          const tier = rect("#luckScoreTier");
          return {
            noOverflow: document.documentElement.scrollWidth <= width,
            allInside: ["#bestDateLabel", "#bestDate", "#bestDateMeta", "#bestDateHint",
              "#latestIssue", "#luckScoreHint", "#luckScoreTier"].every(inside),
            dateLines: lineCount("#bestDate"),
            metaLines: lineCount("#bestDateMeta"),
            scoreRowAligned: max.left >= value.right - 1 && tier.left >= max.right - 1
              && max.top < value.bottom && tier.top < value.bottom,
          };
        }
        """
    )
    assert layout == {
        "noOverflow": True,
        "allInside": True,
        "dateLines": 1,
        "metaLines": 1,
        "scoreRowAligned": True,
    }
    assert _text(page, "#luckScoreTier") == "旺"


def test_history_and_calendar_use_the_same_wording(live_server_url, browser_page):
    calendar = [
        {"draw_date": _days_ahead(5), "label": "推荐开奖日", "day_mode": "守", "score": 100, "advice": "宜静。"},
        {"draw_date": _days_ahead(7), "label": "备选日1", "day_mode": "攻", "score": 61, "advice": "宜动。"},
    ]
    _run_ssq_prediction(browser_page, live_server_url, luck_score=57.6, calendar=calendar)
    page = browser_page
    page.wait_for_function("() => document.querySelectorAll('.fortune-history-card').length === 1")

    history_meta = page.locator(".fortune-history-card > span").first.inner_text()
    assert "财运指数 58/100 · 较旺" in history_meta

    # 日历收在「参考资料」里：推荐日只标「推荐」，不再显示写死的「日运 100」，免得和财运指数混淆。
    page.locator("#referenceDetails > summary").click()
    best = page.locator(".daily-fortune-item.best")
    assert best.count() == 1
    assert "推荐" in best.inner_text()
    assert "日运" not in page.locator("#dailyFortuneCalendar").inner_text()
    assert "备选" in page.locator(".daily-fortune-item").nth(1).inner_text()


def test_legacy_calendar_label_still_highlights_best_day(live_server_url, browser_page):
    calendar = [{"draw_date": _days_ahead(2), "label": "最佳开奖日", "day_mode": "守", "score": 100, "advice": ""}]
    _run_ssq_prediction(browser_page, live_server_url, calendar=calendar)
    browser_page.locator("#referenceDetails > summary").click()
    best = browser_page.locator(".daily-fortune-item.best")
    assert best.count() == 1
    assert "推荐" in best.inner_text()


def test_static_assets_load_oracle_copy_and_drop_today_title_after_ritual():
    html = (PROJECT_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    motion_js = (PROJECT_ROOT / "web" / "motion.js").read_text(encoding="utf-8")
    assert ORACLE_COPY_URL in html
    assert html.index(ORACLE_COPY_URL) < html.index("./app.js?v=")
    assert "未来30天" not in html
    assert "今日财运号" not in motion_js


def test_oracle_copy_has_no_inner_html():
    source = (PROJECT_ROOT / "web" / "oracle-copy.js").read_text(encoding="utf-8")
    assert "innerHTML" not in source
    assert json.dumps("仅供娱乐", ensure_ascii=False).strip('"') in source


def test_result_page_labels_home_records_with_recommended_date(live_server_url, browser_page):
    record = {
        "id": "home-record",
        "created_at": "2026-12-10T08:00:00.000Z",
        "game_key": "ssq",
        "game_label": "双色球",
        "mode_label": "稳财号",
        "input_summary": "阳历1990年 · 辰时 · 杭州",
        "main_numbers": [1, 2, 3, 4, 5, 6],
        "special_numbers": [7],
        "number_text": "01 02 03 04 05 06 07",
        "best_draw_date": "2026-12-22",
        "luck_score": 57.6,
        "review": {"status": "pending", "summary": "等待开奖数据更新后复盘。"},
    }
    browser_page.add_init_script(
        "localStorage.setItem('lotteryLuck.fortuneHistory.v1', "
        f"{json.dumps(json.dumps([record], ensure_ascii=False))});"
    )
    browser_page.goto(f"{live_server_url}/result.html?id=home-record")
    summary = browser_page.locator("#resultSummary").inner_text()
    assert "推荐开奖日" in summary
    assert "2026-12-22" in summary
