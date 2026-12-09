from __future__ import annotations

from collections import Counter
from decimal import Decimal
from typing import Any

from .analysis import filter_candidates
from .candidate_bounds import PUBLIC_ANALYSIS_WINDOW
from .prize_check import grade_for, settle_entry
from .rules import GAME_RULES, parse_numbers

ZERO = Decimal("0")
ROI_DECIMALS = 4

# 回测每期最多 10 注，与前端「每期注数」输入一致。
MAX_PER_ISSUE_COUNT = 10
# 组选不进回测：篮子里的组选包号是另一种票，混进来会让成本口径失真。
BACKTEST_PLAY_TYPES = {"3d": "direct", "pl3": "direct"}
SETTLE_NOTE = "3d/pl3 按直选口径回测"


STRATEGY_PRESETS: dict[str, dict[str, Any]] = {
    "conservative": {
        "label": "保守型",
        "description": "控制连号和近期重复，偏向均衡结构。",
        "conditions": {"exclude_recent": 2, "min_hot": 1, "max_consecutive_run": 2},
    },
    "balanced": {
        "label": "均衡型",
        "description": "兼顾热号、和值、奇偶和结构离散度。",
        "conditions": {"exclude_recent": 1, "min_hot": 1, "max_consecutive_run": 3},
    },
    "aggressive": {
        "label": "激进型",
        "description": "放宽近期限制，增加热号权重。",
        "conditions": {"exclude_recent": 0, "min_hot": 2, "max_consecutive_run": 3},
    },
}


def profit_summary(issue_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Turn a period-by-period ledger into the account a 票友 reads.

    ``issue_results`` is ordered oldest issue first, one row per issue:
    ``{"issue", "cost", "returned", "pending_count"}``. Money stays ``Decimal``
    throughout; only the ratio comes back as a float.

    Drawdown is measured against the running peak of the cumulative net curve,
    and that peak starts at zero: before the first ticket the account is even, so
    an opening losing run is a real drawdown.
    """
    rows = list(issue_results or [])
    total_cost = sum((row["cost"] for row in rows), ZERO)
    total_return = sum((row["returned"] for row in rows), ZERO)
    net = total_return - total_cost

    equity_curve: list[dict[str, Any]] = []
    running = ZERO
    peak = ZERO
    max_drawdown = ZERO
    losing_streak = 0
    longest_losing_streak = 0
    for row in rows:
        running += row["returned"] - row["cost"]
        equity_curve.append({"issue": str(row["issue"]), "net": running})
        peak = max(peak, running)
        max_drawdown = max(max_drawdown, peak - running)
        losing_streak = losing_streak + 1 if row["returned"] == ZERO else 0
        longest_losing_streak = max(longest_losing_streak, losing_streak)

    return {
        "total_cost": total_cost,
        "total_return": total_return,
        "net": net,
        "roi": round(float(net / total_cost), ROI_DECIMALS) if total_cost else 0.0,
        "equity_curve": equity_curve,
        "max_drawdown": max_drawdown,
        "longest_losing_streak": longest_losing_streak,
        "pending_total": sum(int(row.get("pending_count") or 0) for row in rows),
    }


def generate_strategy_candidates(
    game_key: str,
    draws: list[dict[str, Any]],
    request: dict[str, Any] | None = None,
) -> dict[str, Any]:
    game = _require_game(game_key)
    normalized = _normalize_strategy_request(game, request)
    filtered = filter_candidates(game, draws, normalized["conditions"])
    return {
        "game_key": game,
        "preset": normalized["preset"],
        "strategy_name": normalized["label"],
        "description": normalized["description"],
        "conditions": filtered["conditions"],
        "basis": filtered["basis"],
        "diagnostics": _strategy_diagnostics(filtered["conditions"], normalized),
        "candidates": filtered["candidates"],
        "baseline": {
            "label": "随机基准",
            "candidates": _baseline_candidates(game, draws, normalized["candidate_count"]),
        },
        "disclaimer": "策略实验室仅供历史数据分析和娱乐参考，不构成投注建议。",
    }


def backtest_strategy_lab(
    game_key: str,
    draws: list[dict[str, Any]],
    request: dict[str, Any] | None = None,
) -> dict[str, Any]:
    game = _require_game(game_key)
    normalized = _normalize_strategy_request(game, request)
    per_issue_count = normalized["per_issue_count"]
    parsed_draws = [_parse_draw(game, draw) for draw in draws]
    test_count = min(normalized["window"], max(0, len(parsed_draws) - 1))
    rows = []
    strategy_ledger = []
    baseline_ledger = []
    grade_counts: Counter[str] = Counter()
    baseline_grade_counts: Counter[str] = Counter()

    for index in range(test_count):
        target = parsed_draws[index]
        history_rows = draws[index + 1 :]
        issue_grades = _issue_grades(draws[index])
        generated = generate_strategy_candidates(
            game,
            history_rows,
            {
                "preset": normalized["preset"],
                "candidate_count": per_issue_count,
                "conditions": normalized["custom_conditions"],
            },
        )
        candidates = generated["candidates"][:per_issue_count] or [{"main": [], "special": []}]
        baseline_candidates = _baseline_candidates(
            game, history_rows, per_issue_count, seed_text=target["issue"]
        )
        candidate = candidates[0]
        baseline_candidate = baseline_candidates[0]

        settled = _settle_candidates(game, candidates, target, issue_grades)
        baseline_settled = _settle_candidates(game, baseline_candidates, target, issue_grades)
        strategy_ledger.append(_ledger_row(target["issue"], settled))
        baseline_ledger.append(_ledger_row(target["issue"], baseline_settled))
        grade_counts.update(_won_grade_names(settled))
        baseline_grade_counts.update(_won_grade_names(baseline_settled))
        best = _best_settled(settled)

        rows.append(
            {
                "issue": target["issue"],
                "draw_date": target["draw_date"],
                "actual": {"main": target["main"], "special": target["special"]},
                "candidate": {"main": candidate["main"], "special": candidate.get("special", [])},
                "baseline_candidate": baseline_candidate,
                "main_hits": len(set(candidate["main"]) & set(target["main"])),
                "special_hits": len(set(candidate.get("special", [])) & set(target["special"])),
                "baseline_main_hits": len(set(baseline_candidate["main"]) & set(target["main"])),
                "baseline_special_hits": len(
                    set(baseline_candidate.get("special", [])) & set(target["special"])
                ),
                "grade_name": best["grade_name"] if best else None,
                "returned": str(_returned(settled)),
                "entries": [_entry_row(item) for item in settled],
            }
        )

    average = _average(row["main_hits"] for row in rows)
    baseline_average = _average(row["baseline_main_hits"] for row in rows)
    # 盈亏曲线按期号升序，逐期明细按期号降序，两者共用同一批结算结果。
    payload = {
        "game_key": game,
        "preset": normalized["preset"],
        "strategy_name": normalized["label"],
        "conditions": normalized["conditions"],
        "tested_draws": len(rows),
        "per_issue_count": per_issue_count,
        "average_main_hits": round(average, 2),
        "max_main_hits": max((row["main_hits"] for row in rows), default=0),
        "baseline_average_main_hits": round(baseline_average, 2),
        "baseline_max_main_hits": max((row["baseline_main_hits"] for row in rows), default=0),
        "hit_distribution": _hit_distribution(rows),
        "profit": _serialized_profit(list(reversed(strategy_ledger)), grade_counts),
        "baseline_profit": _serialized_profit(list(reversed(baseline_ledger)), baseline_grade_counts),
        "rows": rows[:20],
        "disclaimer": "策略回测只说明历史样本表现，不代表未来结果。",
    }
    if game in BACKTEST_PLAY_TYPES:
        payload["settle_note"] = SETTLE_NOTE
    return payload


def _issue_grades(draw: dict[str, Any]) -> list[dict[str, Any]]:
    """Prize grades of that issue, when the caller attached them to the draw row."""
    grades = draw.get("grades")
    return list(grades) if isinstance(grades, list) else []


def _settle_candidates(
    game_key: str,
    candidates: list[dict[str, Any]],
    target: dict[str, Any],
    issue_grades: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    play_type = BACKTEST_PLAY_TYPES.get(game_key)
    draw = {"main_numbers": target["main"], "special_numbers": target["special"]}
    settled = []
    for candidate in candidates:
        entry = {
            "main": list(candidate.get("main") or []),
            "special": list(candidate.get("special") or []),
            "play_type": play_type,
        }
        try:
            grade = grade_for(game_key, entry, draw)
        except ValueError:
            # 条件太紧时可能生成不出合规号码，这一注不计成本也不计回收。
            continue
        settled.append({**settle_entry(game_key, grade, entry, issue_grades), **entry})
    return settled


def _ledger_row(issue: str, settled: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "issue": issue,
        "cost": sum((item["cost"] for item in settled), ZERO),
        "returned": _returned(settled),
        "pending_count": sum(1 for item in settled if item["amount_pending"]),
    }


def _returned(settled: list[dict[str, Any]]) -> Decimal:
    return sum((item["amount"] for item in settled if item["amount"] is not None), ZERO)


def _won_grade_names(settled: list[dict[str, Any]]) -> list[str]:
    return [item["grade_name"] for item in settled if item["grade_key"] is not None]


def _best_settled(settled: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The ticket that decides the row's headline grade: the best paying winner."""
    if not settled:
        return None
    best = max(settled, key=lambda item: (item["grade_key"] is not None, item["amount"] or ZERO))
    return best if best["grade_key"] is not None else None


def _entry_row(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "main": list(item["main"]),
        "special": list(item["special"]),
        "grade_name": item["grade_name"],
        "returned": str(item["amount"] if item["amount"] is not None else ZERO),
    }


def _serialized_profit(
    ledger: list[dict[str, Any]],
    grade_counts: Counter[str],
) -> dict[str, Any]:
    summary = profit_summary(ledger)
    return {
        "total_cost": str(summary["total_cost"]),
        "total_return": str(summary["total_return"]),
        "net": str(summary["net"]),
        "roi": summary["roi"],
        "max_drawdown": str(summary["max_drawdown"]),
        "longest_losing_streak": summary["longest_losing_streak"],
        "pending_total": summary["pending_total"],
        "equity_curve": [
            {"issue": point["issue"], "net": str(point["net"])}
            for point in summary["equity_curve"]
        ],
        "grade_histogram": dict(grade_counts),
    }


def compare_strategy_presets(
    game_key: str,
    draws: list[dict[str, Any]],
    request: dict[str, Any] | None = None,
) -> dict[str, Any]:
    game = _require_game(game_key)
    request = request or {}
    rows = []
    for preset in STRATEGY_PRESETS:
        result = backtest_strategy_lab(
            game,
            draws,
            {
                "preset": preset,
                "window": request.get("window"),
                "candidate_count": request.get("candidate_count", 1),
                "per_issue_count": request.get("per_issue_count"),
                "conditions": request.get("conditions") or {},
            },
        )
        rows.append(
            {
                "preset": result["preset"],
                "strategy_name": result["strategy_name"],
                "tested_draws": result["tested_draws"],
                "average_main_hits": result["average_main_hits"],
                "max_main_hits": result["max_main_hits"],
                "baseline_average_main_hits": result["baseline_average_main_hits"],
                "hit_distribution": result["hit_distribution"],
                "profit": result["profit"],
                "baseline_profit": result["baseline_profit"],
            }
        )
    # 排序口径跟着回测一起换成净盈亏：命中个数不区分奖级，钱区分。
    rows.sort(
        key=lambda row: (-Decimal(row["profit"]["net"]), -row["max_main_hits"], row["preset"])
    )
    return {
        "game_key": game,
        "window": _bounded_int(request.get("window"), 100, 1, PUBLIC_ANALYSIS_WINDOW),
        "strategies": rows,
        "disclaimer": "策略对比只说明历史样本表现，不代表未来结果。",
    }


def _normalize_strategy_request(game_key: str, request: dict[str, Any] | None) -> dict[str, Any]:
    request = request or {}
    preset_key = str(request.get("preset") or "balanced").strip()
    if preset_key not in STRATEGY_PRESETS:
        preset_key = "balanced"
    preset = STRATEGY_PRESETS[preset_key]
    candidate_count = _bounded_int(request.get("candidate_count"), 5, 1, 30)
    custom_conditions = request.get("conditions") if isinstance(request.get("conditions"), dict) else {}
    conditions = {
        **_game_condition_defaults(game_key, preset_key),
        **preset["conditions"],
        **custom_conditions,
        "count": candidate_count,
    }
    return {
        "preset": preset_key,
        "label": preset["label"],
        "description": preset["description"],
        "candidate_count": candidate_count,
        "per_issue_count": _bounded_int(
            request.get("per_issue_count"), 1, 1, MAX_PER_ISSUE_COUNT
        ),
        "window": _bounded_int(request.get("window"), 100, 1, PUBLIC_ANALYSIS_WINDOW),
        "conditions": conditions,
        "custom_conditions": custom_conditions,
    }


def _game_condition_defaults(game_key: str, preset_key: str) -> dict[str, Any]:
    rule = GAME_RULES[game_key]
    odd = (rule.main_count + 1) // 2
    even = rule.main_count - odd
    minimum = min(rule.main_range)
    maximum = max(rule.main_range)
    middle_sum = rule.main_count * (minimum + maximum)
    bands = {
        "conservative": (0.38, 0.62),
        "balanced": (0.33, 0.68),
        "aggressive": (0.28, 0.74),
    }
    low, high = bands[preset_key]
    return {
        "odd_even": f"{odd}:{even}",
        "sum_min": int(middle_sum * low),
        "sum_max": int(middle_sum * high),
    }


def _strategy_diagnostics(
    conditions: dict[str, Any],
    normalized: dict[str, Any],
) -> dict[str, Any]:
    active = [
        key
        for key, value in conditions.items()
        if key != "count" and value not in (None, "", [], 0, 99)
    ]
    return {
        "preset_label": normalized["label"],
        "condition_count": len(active),
        "active_conditions": active,
    }


def _baseline_candidates(
    game_key: str,
    draws: list[dict[str, Any]],
    count: int,
    seed_text: str = "",
) -> list[dict[str, Any]]:
    return [
        _baseline_candidate(game_key, f"{seed_text}:{len(draws)}:{index}", index)
        for index in range(count)
    ]


def _baseline_candidate(game_key: str, seed_text: str, offset: int) -> dict[str, Any]:
    rule = GAME_RULES[game_key]
    main = _deterministic_numbers(list(rule.main_range), rule.main_count, seed_text, offset, rule.allow_repeat)
    special = (
        _deterministic_numbers(list(rule.special_range or []), rule.special_count, seed_text, offset + 7, False)
        if rule.special_count
        else []
    )
    return {
        "main": main,
        "special": special,
        "score": 0,
        "tags": ["随机基准"],
    }


def _deterministic_numbers(
    pool: list[int],
    pick_count: int,
    seed_text: str,
    offset: int,
    allow_repeat: bool,
) -> list[int]:
    if not pool or pick_count <= 0:
        return []
    seed = sum((index + 1) * ord(char) for index, char in enumerate(seed_text)) + offset * 17
    if allow_repeat:
        return [pool[(seed + index * 3) % len(pool)] for index in range(pick_count)]
    rotated = pool[seed % len(pool) :] + pool[: seed % len(pool)]
    return sorted(rotated[:pick_count])


def _parse_draw(game_key: str, draw: dict[str, Any]) -> dict[str, Any]:
    parsed = parse_numbers(
        game_key,
        str(draw.get("red_numbers") or ""),
        str(draw.get("blue_number") or ""),
    )
    return {
        "issue": str(draw.get("issue") or ""),
        "draw_date": str(draw.get("draw_date") or ""),
        "main": parsed["main"],
        "special": parsed["special"],
    }


def _hit_distribution(rows: list[dict[str, Any]]) -> list[dict[str, int]]:
    counts = Counter(row["main_hits"] for row in rows)
    return [{"hits": hits, "count": counts[hits]} for hits in sorted(counts)]


def _average(values: Any) -> float:
    rows = list(values)
    return sum(rows) / len(rows) if rows else 0.0


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(number, minimum), maximum)


def _require_game(game_key: str) -> str:
    game = game_key.strip().lower()
    if game not in GAME_RULES:
        raise ValueError(f"unsupported game_key: {game}")
    return game
