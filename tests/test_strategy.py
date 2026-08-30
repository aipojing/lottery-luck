from decimal import Decimal as D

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
