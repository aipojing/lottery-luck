from decimal import Decimal as D

import pytest

from lottery_luck.strategy import (
    STRATEGY_PRESETS,
    backtest_strategy_lab,
    compare_strategy_presets,
    generate_strategy_candidates,
    profit_summary,
)


def _ssq_draws():
    return [
        {"issue": "008", "draw_date": "2026-06-20", "red_numbers": "01,04,09,16,27,32", "blue_number": "06"},
        {"issue": "007", "draw_date": "2026-06-18", "red_numbers": "03,08,12,19,24,31", "blue_number": "11"},
        {"issue": "006", "draw_date": "2026-06-16", "red_numbers": "02,06,14,17,22,33", "blue_number": "01"},
        {"issue": "005", "draw_date": "2026-06-14", "red_numbers": "01,07,11,18,25,29", "blue_number": "13"},
        {"issue": "004", "draw_date": "2026-06-12", "red_numbers": "05,09,15,21,28,30", "blue_number": "02"},
        {"issue": "003", "draw_date": "2026-06-10", "red_numbers": "02,04,10,20,26,32", "blue_number": "08"},
        {"issue": "002", "draw_date": "2026-06-08", "red_numbers": "06,13,17,23,27,31", "blue_number": "09"},
        {"issue": "001", "draw_date": "2026-06-06", "red_numbers": "03,05,08,14,22,33", "blue_number": "16"},
    ]


def test_strategy_presets_are_available_for_strategy_lab():
    assert set(STRATEGY_PRESETS) == {"conservative", "balanced", "aggressive"}
    assert STRATEGY_PRESETS["balanced"]["label"] == "均衡型"
    assert STRATEGY_PRESETS["conservative"]["conditions"]["max_consecutive_run"] == 2


def test_generate_strategy_candidates_returns_candidates_diagnostics_and_baseline():
    payload = generate_strategy_candidates(
        "ssq",
        _ssq_draws(),
        {"preset": "balanced", "candidate_count": 5},
    )

    assert payload["game_key"] == "ssq"
    assert payload["preset"] == "balanced"
    assert payload["strategy_name"] == "均衡型"
    assert payload["conditions"]["count"] == 5
    assert payload["candidates"]
    assert len(payload["baseline"]["candidates"]) == 5
    assert payload["diagnostics"]["condition_count"] >= 4
    assert "不构成投注建议" in payload["disclaimer"]


def test_generate_strategy_candidates_applies_custom_condition_overrides():
    payload = generate_strategy_candidates(
        "ssq",
        _ssq_draws(),
        {
            "preset": "balanced",
            "candidate_count": 3,
            "conditions": {"tail_exclude": [0], "ac_min": 4},
        },
    )

    assert payload["conditions"]["tail_exclude"] == [0]
    assert payload["conditions"]["ac_min"] == 4
    assert payload["candidates"]
    for candidate in payload["candidates"]:
        assert candidate["ac_value"] >= 4
        assert all(number % 10 != 0 for number in candidate["main"])


def test_backtest_strategy_lab_returns_distribution_and_random_baseline():
    payload = backtest_strategy_lab(
        "ssq",
        _ssq_draws(),
        {"preset": "balanced", "window": 3, "candidate_count": 1},
    )

    assert payload["tested_draws"] == 3
    assert payload["average_main_hits"] >= 0
    assert payload["baseline_average_main_hits"] >= 0
    assert payload["hit_distribution"]
    assert sum(row["count"] for row in payload["hit_distribution"]) == 3
    assert payload["rows"][0]["baseline_candidate"]["main"]
    assert "不代表未来结果" in payload["disclaimer"]


def test_compare_strategy_presets_sorts_by_average_hits():
    payload = compare_strategy_presets(
        "ssq",
        _ssq_draws(),
        {"window": 3, "candidate_count": 1},
    )

    assert len(payload["strategies"]) == 3
    assert payload["strategies"][0]["average_main_hits"] >= payload["strategies"][-1]["average_main_hits"]
    assert {row["preset"] for row in payload["strategies"]} == {"conservative", "balanced", "aggressive"}


# =========================== 盈亏聚合（P0-4 Task 1）=========================


def _row(issue, cost, returned, pending=0):
    return {"issue": issue, "cost": D(cost), "returned": D(returned), "pending_count": pending}


def test_profit_summary_basic():
    rows = [_row("1", "2", "0"), _row("2", "2", "0"), _row("3", "2", "10"),
            _row("4", "2", "0"), _row("5", "2", "0")]
    s = profit_summary(rows)
    assert s["total_cost"] == D("10")
    assert s["total_return"] == D("10")
    assert s["net"] == D("0")
    assert s["roi"] == 0.0
    # 累计净值: -2, -4, 4, 2, 0；峰值 -2,-2,4,4,4 → 回撤 0,2,0,2,4
    assert [p["net"] for p in s["equity_curve"]] == [D("-2"), D("-4"), D("4"), D("2"), D("0")]
    assert s["max_drawdown"] == D("4")
    assert s["longest_losing_streak"] == 2


def test_profit_summary_all_losing():
    s = profit_summary([_row("1", "2", "0"), _row("2", "2", "0"), _row("3", "2", "0")])
    assert s["net"] == D("-6") and s["max_drawdown"] == D("6") and s["longest_losing_streak"] == 3


def test_profit_summary_empty():
    s = profit_summary([])
    assert s["total_cost"] == D("0") and s["roi"] == 0.0 and s["equity_curve"] == []


def test_profit_summary_pending_counted():
    s = profit_summary([_row("1", "2", "0", pending=1)])
    assert s["pending_total"] == 1


def test_profit_summary_roi_keeps_four_decimals():
    s = profit_summary([_row("1", "2", "0"), _row("2", "2", "3")])

    # net = 1 - 4 = -1；roi = -1 / 4
    assert s["net"] == D("-1")
    assert s["roi"] == -0.25


def test_profit_summary_roi_rounds_to_four_decimals():
    s = profit_summary([_row(str(index), "2", "0") for index in range(3)] + [_row("3", "2", "3")])

    # net = 3 - 8 = -5；roi = -5 / 8 = -0.625
    assert s["roi"] == -0.625

    rows = [_row("1", "3", "0"), _row("2", "3", "1")]
    # net = 1 - 6 = -5；roi = -5/6 = -0.8333333… → 4 位小数
    assert profit_summary(rows)["roi"] == -0.8333


def test_profit_summary_equity_curve_keeps_issue_order():
    rows = [_row("2026001", "2", "0"), _row("2026002", "2", "50")]
    s = profit_summary(rows)

    assert [point["issue"] for point in s["equity_curve"]] == ["2026001", "2026002"]
    assert s["max_drawdown"] == D("2")


def test_profit_summary_has_no_drawdown_on_a_rising_curve():
    s = profit_summary([_row("1", "2", "10"), _row("2", "2", "10")])

    assert s["max_drawdown"] == D("0")
    assert s["longest_losing_streak"] == 0


def test_profit_summary_does_not_mutate_its_input():
    rows = [_row("1", "2", "0"), _row("2", "2", "10")]
    snapshot = [dict(row) for row in rows]

    profit_summary(rows)

    assert rows == snapshot


def test_profit_summary_sums_pending_across_issues():
    s = profit_summary([_row("1", "2", "0", pending=2), _row("2", "2", "0", pending=3)])

    assert s["pending_total"] == 5


# ===================== 回测接入奖级与盈亏（P0-4 Task 2）=====================


def _ssq_history():
    """Five older ssq draws; the backtest window is built on top of them."""
    return [
        {"issue": "2026005", "draw_date": "2026-06-15", "red_numbers": "02,07,13,20,25,30", "blue_number": "05"},
        {"issue": "2026004", "draw_date": "2026-06-13", "red_numbers": "01,06,14,21,26,31", "blue_number": "09"},
        {"issue": "2026003", "draw_date": "2026-06-11", "red_numbers": "04,11,15,22,27,33", "blue_number": "12"},
        {"issue": "2026002", "draw_date": "2026-06-09", "red_numbers": "03,08,17,23,28,32", "blue_number": "03"},
        {"issue": "2026001", "draw_date": "2026-06-07", "red_numbers": "05,09,16,24,29,31", "blue_number": "07"},
    ]


def _strategy_pick(history, count=1):
    """The very ticket the backtest will generate for the newest issue."""
    generated = generate_strategy_candidates(
        "ssq",
        history,
        {"preset": "balanced", "candidate_count": count, "conditions": {}},
    )
    return generated["candidates"]


def _target_draw(issue, red_numbers, blue_number, grades=None):
    draw = {
        "issue": issue,
        "draw_date": "2026-06-17",
        "red_numbers": red_numbers,
        "blue_number": blue_number,
    }
    if grades is not None:
        draw["grades"] = grades
    return draw


def _sixth_prize_fixture():
    """Blue matches, reds miss entirely → 六等奖 (5 元 fixed)."""
    history = _ssq_history()
    pick = _strategy_pick(history)[0]
    misses = [f"{n:02d}" for n in range(1, 34) if n not in pick["main"]][:6]
    target = _target_draw("2026006", ",".join(misses), f"{pick['special'][0]:02d}")
    return [target, *history]


def test_backtest_settles_every_issue_into_money():
    result = backtest_strategy_lab("ssq", _sixth_prize_fixture(), {"window": 100})

    assert result["tested_draws"] == 5
    assert result["profit"]["total_cost"] == "10"
    assert "六等奖" in result["profit"]["grade_histogram"]
    assert result["per_issue_count"] == 1


def test_backtest_reports_a_baseline_profit_with_the_same_shape():
    result = backtest_strategy_lab("ssq", _sixth_prize_fixture(), {"window": 100})

    assert set(result["baseline_profit"]) == set(result["profit"])
    assert result["baseline_profit"]["total_cost"] == "10"


def test_backtest_rows_report_the_grade_and_the_money_back():
    result = backtest_strategy_lab("ssq", _sixth_prize_fixture(), {"window": 100})

    newest = result["rows"][0]
    assert newest["grade_name"] == "六等奖"
    assert newest["returned"] == "5"
    assert newest["entries"][0]["grade_name"] == "六等奖"
    assert newest["entries"][0]["returned"] == "5"
    assert all("grade_name" in row and "returned" in row for row in result["rows"])


def test_backtest_uses_the_real_floating_prize_of_that_issue():
    history = _ssq_history()
    pick = _strategy_pick(history)[0]
    grades = [
        {"grade_key": "1", "grade_name": "一等奖", "winners": 3, "single_amount": D("7654321")},
        {"grade_key": "2", "grade_name": "二等奖", "winners": 88, "single_amount": D("123456")},
    ]
    target = _target_draw(
        "2026006",
        ",".join(f"{n:02d}" for n in pick["main"]),
        f"{pick['special'][0]:02d}",
        grades=grades,
    )

    result = backtest_strategy_lab("ssq", [target, *history], {"window": 100})

    newest = result["rows"][0]
    assert newest["grade_name"] == "一等奖"
    # 当期真实开奖的单注奖金，不是固定表也不是估值
    assert newest["returned"] == "7654321"
    assert result["profit"]["total_return"].startswith("7654321")


def test_backtest_falls_back_to_the_fixed_table_without_issue_grades():
    result = backtest_strategy_lab("ssq", _sixth_prize_fixture(), {"window": 100})

    assert result["rows"][0]["returned"] == "5"


def test_backtest_scales_cost_with_per_issue_count():
    result = backtest_strategy_lab(
        "ssq", _sixth_prize_fixture(), {"window": 100, "per_issue_count": 5}
    )

    assert result["per_issue_count"] == 5
    assert result["profit"]["total_cost"] == "50"
    assert result["baseline_profit"]["total_cost"] == "50"
    assert len(result["rows"][0]["entries"]) == 5


@pytest.mark.parametrize(("requested", "expected"), [(1, 1), (10, 10), (0, 1), (11, 10), (None, 1)])
def test_backtest_clamps_per_issue_count(requested, expected):
    result = backtest_strategy_lab(
        "ssq", _sixth_prize_fixture(), {"window": 100, "per_issue_count": requested}
    )

    assert result["per_issue_count"] == expected


def test_backtest_keeps_every_legacy_field():
    legacy_keys = {
        "game_key", "preset", "strategy_name", "conditions", "tested_draws",
        "average_main_hits", "max_main_hits", "baseline_average_main_hits",
        "baseline_max_main_hits", "hit_distribution", "rows", "disclaimer",
    }
    result = backtest_strategy_lab("ssq", _sixth_prize_fixture(), {"window": 100})

    assert legacy_keys <= set(result)
    legacy_row_keys = {
        "issue", "draw_date", "actual", "candidate", "baseline_candidate",
        "main_hits", "special_hits", "baseline_main_hits", "baseline_special_hits",
    }
    assert legacy_row_keys <= set(result["rows"][0])


def test_backtest_is_deterministic():
    first = backtest_strategy_lab("ssq", _sixth_prize_fixture(), {"window": 100})
    second = backtest_strategy_lab("ssq", _sixth_prize_fixture(), {"window": 100})

    assert first == second


def test_digit_games_are_backtested_as_the_direct_play():
    draws = [
        {"issue": f"20261{index:02d}", "draw_date": "2026-06-17", "red_numbers": "1,2,3", "blue_number": ""}
        for index in range(6)
    ]

    result = backtest_strategy_lab("3d", draws, {"window": 100})

    assert result["settle_note"] == "3d/pl3 按直选口径回测"


def test_lottery_games_have_no_settle_note():
    result = backtest_strategy_lab("ssq", _sixth_prize_fixture(), {"window": 100})

    assert "settle_note" not in result


def test_compare_ranks_presets_by_net_profit():
    payload = compare_strategy_presets("ssq", _sixth_prize_fixture(), {"window": 100})

    nets = [D(row["profit"]["net"]) for row in payload["strategies"]]
    assert nets == sorted(nets, reverse=True)
    assert all("profit" in row for row in payload["strategies"])
