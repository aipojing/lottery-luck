"""SQL readers for draws and their prize grades.

These live apart from ``repository`` so that the settlement layer can read draws
without importing the whole repository (and the import cycle that came with it).
Every function takes an open connection; opening one is the repository's job.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .draw_detail import normalized_grades

DRAW_COLUMNS = "game_key, game_name, issue, draw_date, week, red_numbers, blue_number, sales, pool_money, content"
# DRAW_COLUMNS stays as it is: several callers unpack exactly those columns.
# The draw detail page needs three more columns, so it gets its own list.
DRAW_DETAIL_COLUMNS = DRAW_COLUMNS + ", prizegrades_json, details_url, video_url"
PRIZE_GRADE_COLUMNS = "grade_index, grade_type, type_num, type_money"
# Columns only the detail page needs; callers of the graded reader get the
# familiar DRAW_COLUMNS shape plus "grades".
DETAIL_ONLY_COLUMNS = ("prizegrades_json", "details_url", "video_url")



def draws_page(
    connection: sqlite3.Connection,
    game_key: str,
    before_issue: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Draws for one game, newest issue first, optionally older than an issue.

    Issues are compared as integers: the stored values are zero padded strings
    whose lexical order breaks as soon as the padding width changes.
    """
    conditions = ["game_key = ?"]
    parameters: list[Any] = [game_key]
    if before_issue:
        conditions.append("CAST(issue AS INTEGER) < CAST(? AS INTEGER)")
        parameters.append(before_issue)
    parameters.append(limit)
    sql = f"""
    SELECT {DRAW_COLUMNS}
    FROM draws
    WHERE {" AND ".join(conditions)}
    ORDER BY CAST(issue AS INTEGER) DESC
    LIMIT ?
    """
    return [dict(row) for row in connection.execute(sql, tuple(parameters))]


def draw_detail_row(
    connection: sqlite3.Connection,
    game_key: str,
    issue: str,
) -> dict[str, Any] | None:
    sql = f"""
    SELECT {DRAW_DETAIL_COLUMNS}
    FROM draws
    WHERE game_key = ? AND issue = ?
    LIMIT 1
    """
    row = connection.execute(sql, (game_key, issue)).fetchone()
    return None if row is None else dict(row)


def draw_by_date(
    connection: sqlite3.Connection,
    game_key: str,
    draw_date: str,
) -> dict[str, Any] | None:
    """The draw on one calendar day. Uses the same columns as issue lookup."""
    text = str(draw_date or "")[:10]
    if len(text) != 10:
        return None
    sql = f"""
    SELECT {DRAW_COLUMNS}
    FROM draws
    WHERE game_key = ? AND substr(draw_date, 1, 10) = ?
    ORDER BY issue DESC
    LIMIT 1
    """
    row = connection.execute(sql, (game_key, text)).fetchone()
    return None if row is None else dict(row)


def prize_grade_rows(
    connection: sqlite3.Connection,
    game_key: str,
    issue: str,
) -> list[dict[str, Any]]:
    """Prize grade rows of one draw, ordered by numeric grade index."""
    sql = f"""
    SELECT {PRIZE_GRADE_COLUMNS}
    FROM prizegrades
    WHERE game_key = ? AND issue = ?
    ORDER BY CAST(grade_index AS INTEGER) ASC
    """
    return [dict(row) for row in connection.execute(sql, (game_key, issue))]


def adjacent_issues(
    connection: sqlite3.Connection,
    game_key: str,
    issue: str,
) -> dict[str, str | None]:
    """The issue just before and just after ``issue`` on the issue number line."""
    previous_row = connection.execute(
        """
        SELECT issue
        FROM draws
        WHERE game_key = ? AND CAST(issue AS INTEGER) < CAST(? AS INTEGER)
        ORDER BY CAST(issue AS INTEGER) DESC
        LIMIT 1
        """,
        (game_key, issue),
    ).fetchone()
    next_row = connection.execute(
        """
        SELECT issue
        FROM draws
        WHERE game_key = ? AND CAST(issue AS INTEGER) > CAST(? AS INTEGER)
        ORDER BY CAST(issue AS INTEGER) ASC
        LIMIT 1
        """,
        (game_key, issue),
    ).fetchone()
    return {
        "prev_issue": None if previous_row is None else str(previous_row["issue"]),
        "next_issue": None if next_row is None else str(next_row["issue"]),
    }


def recent_draws_with_grades(
    connection: sqlite3.Connection,
    game_key: str,
    limit: int = 100,
    *,
    grades_limit: int | None = None,
) -> list[dict[str, Any]]:
    """``recent_draws`` rows plus each issue's normalized prize grades.

    The backtest settles real money against the prizes a draw actually paid, so
    it needs the grades alongside the numbers. ``grades_limit`` keeps the extra
    read proportional to the tested window instead of the whole history buffer;
    rows past it come back without a ``grades`` key.
    """
    sql = f"""
    SELECT {DRAW_DETAIL_COLUMNS}
    FROM draws
    WHERE game_key = ?
    ORDER BY draw_date DESC, issue DESC
    LIMIT ?
    """
    rows = [dict(row) for row in connection.execute(sql, (game_key, limit))]
    graded = rows if grades_limit is None else rows[:grades_limit]
    prize_rows = _prize_rows_by_issue(
        connection,
        game_key,
        [str(row["issue"]) for row in graded],
    )
    graded_issues = {str(row["issue"]) for row in graded}
    result = []
    for row in rows:
        issue = str(row["issue"])
        draw = {key: value for key, value in row.items() if key not in DETAIL_ONLY_COLUMNS}
        if issue in graded_issues:
            draw["grades"] = normalized_grades(
                game_key,
                prize_rows.get(issue, []),
                row.get("prizegrades_json"),
            )
        result.append(draw)
    return result


def _prize_rows_by_issue(
    connection: sqlite3.Connection,
    game_key: str,
    issues: list[str],
) -> dict[str, list[dict[str, Any]]]:
    """All prize grade rows for many issues in one round trip."""
    if not issues:
        return {}
    placeholders = ",".join("?" for _ in issues)
    sql = f"""
    SELECT issue, {PRIZE_GRADE_COLUMNS}
    FROM prizegrades
    WHERE game_key = ? AND issue IN ({placeholders})
    ORDER BY issue, CAST(grade_index AS INTEGER) ASC
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in connection.execute(sql, (game_key, *issues)):
        grouped.setdefault(str(row["issue"]), []).append(dict(row))
    return grouped
