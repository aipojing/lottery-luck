import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from .config import CW_API_URL
from .data_health import duration_ms, record_crawl_log, utc_now_iso
from .database import connect_database


USER_AGENT = "lottery-luck-crawler/0.1 (+https://www.cwl.gov.cn)"


def _first_value(row: dict[str, Any], *names: str, default: Any = "") -> Any:
    for name in names:
        value = row.get(name)
        if value is not None:
            return value
    return default


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ",".join(str(item) for item in value)
    return str(value)


def _json_stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _split_draw_date(value: Any) -> tuple[str, str]:
    text = _stringify(value).strip()
    match = re.match(r"^(\d{4}-\d{2}-\d{2})\s*(?:[（(]\s*([^）)]+?)\s*[）)])?$", text)
    if not match:
        return text, ""
    return match.group(1), match.group(2) or ""


def normalize_api_row(game_key: str, row: dict[str, Any]) -> dict[str, Any]:
    draw_date, parsed_week = _split_draw_date(
        _first_value(row, "date", "draw_date", "drawDate")
    )
    week = _stringify(_first_value(row, "week", "weekday", default=parsed_week))

    return {
        "game_key": game_key,
        "issue": _stringify(_first_value(row, "code", "issue")),
        "game_name": _stringify(_first_value(row, "name", "game_name", "gameName")),
        "draw_date": draw_date,
        "week": week,
        "red_numbers": _stringify(_first_value(row, "red", "red_numbers", "redNumbers")),
        "blue_number": _stringify(_first_value(row, "blue", "blue_number", "blueNumber")),
        "sales": _stringify(_first_value(row, "sales")),
        "pool_money": _stringify(_first_value(row, "poolmoney", "pool_money", "poolMoney")),
        "content": _stringify(_first_value(row, "content")),
        "details_url": _stringify(
            _first_value(row, "detailsLink", "details_url", "detailsUrl")
        ),
        "video_url": _stringify(_first_value(row, "videoLink", "video_url", "videoUrl")),
        "blue2": _stringify(_first_value(row, "blue2")),
        "prizegrades_json": _json_stringify(
            _first_value(row, "prizegrades", "prizeGrades")
        ),
        "special_rule_info": _stringify(
            _first_value(row, "specialRuleInfo", "special_rule_info")
        ),
        "prize_special_info": _stringify(
            _first_value(row, "prizeSpecialInfo", "prize_special_info")
        ),
        "comp_limit_info": _stringify(
            _first_value(row, "compLimitInfo", "comp_limit_info")
        ),
        "fyj_count": _stringify(_first_value(row, "fyjCount", "fyj_count")),
        "fyj_money": _stringify(_first_value(row, "fyjMoney", "fyj_money")),
        "raw_json": json.dumps(row, ensure_ascii=False, sort_keys=True),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def _draw_columns(connection: sqlite3.Connection) -> list[str]:
    return [row[1] for row in connection.execute("PRAGMA table_info(draws)")]


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _prepare_draw_upsert(
    draw: dict[str, Any],
    available_columns: list[str],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    columns = tuple(column for column in available_columns if column in draw)
    if "game_key" not in columns or "issue" not in columns:
        raise ValueError("draws table and draw data must include game_key and issue")

    game_key = _stringify(draw.get("game_key")).strip()
    issue = _stringify(draw.get("issue")).strip()
    if not game_key:
        raise ValueError("game_key must be non-empty")
    if not issue:
        raise ValueError("issue must be non-empty")

    values = []
    for column in columns:
        if column == "game_key":
            values.append(game_key)
        elif column == "issue":
            values.append(issue)
        else:
            values.append(_stringify(draw[column]))
    return columns, tuple(values)


def _draw_upsert_sql(columns: tuple[str, ...]) -> str:
    placeholders = ", ".join("?" for _ in columns)
    column_sql = ", ".join(_quote_identifier(column) for column in columns)
    update_columns = [column for column in columns if column not in {"game_key", "issue"}]

    if update_columns:
        update_sql = ", ".join(
            f"{_quote_identifier(column)} = excluded.{_quote_identifier(column)}"
            for column in update_columns
        )
        conflict_sql = f"DO UPDATE SET {update_sql}"
    else:
        conflict_sql = "DO NOTHING"

    return f"""
    INSERT INTO draws ({column_sql})
    VALUES ({placeholders})
    ON CONFLICT(game_key, issue) {conflict_sql}
    """


def upsert_draw(connection: sqlite3.Connection, draw: dict[str, Any]) -> None:
    columns, values = _prepare_draw_upsert(draw, _draw_columns(connection))
    connection.execute(_draw_upsert_sql(columns), values)


def upsert_draws(connection: sqlite3.Connection, draws: list[dict[str, Any]]) -> None:
    if not draws:
        return

    available_columns = _draw_columns(connection)
    batches: dict[tuple[str, ...], list[tuple[str, ...]]] = {}
    for draw in draws:
        columns, values = _prepare_draw_upsert(draw, available_columns)
        batches.setdefault(columns, []).append(values)

    for columns, values in batches.items():
        connection.executemany(_draw_upsert_sql(columns), values)


EMPTY_GRADES = ("", "[]")


def _has_grades(value: Any) -> bool:
    return _stringify(value).strip() not in EMPTY_GRADES


def _incoming_should_replace(
    stored: tuple[Any, str],
    draw: dict[str, Any],
    can_refill: bool,
) -> bool:
    stored_grades, stored_source = stored
    incoming_source = str(draw.get("draw_source") or "")
    if stored_source == "mirror" and incoming_source == "official":
        return True
    if stored_source == "official" and incoming_source == "mirror":
        return False
    if not can_refill:
        return False
    return not _has_grades(stored_grades) and _has_grades(draw.get("prizegrades_json"))


def ensure_draw_source_column(connection: sqlite3.Connection) -> None:
    """Remember whether a row came from the official feed or the mirror."""
    if "draw_source" in _draw_columns(connection):
        return
    connection.execute(
        "ALTER TABLE draws ADD COLUMN draw_source TEXT NOT NULL DEFAULT ''"
    )


def run_with_one_retry(connection: sqlite3.Connection, operation: Callable[[], int]) -> int:
    """Run a game write once, and once more after rolling back the first failure."""
    try:
        return operation()
    except Exception:
        connection.rollback()
        return operation()


def upsert_new_draws(
    connection: sqlite3.Connection,
    draws: list[dict[str, Any]],
    *,
    refill_missing_grades: bool = False,
) -> int:
    """Insert unseen issues; existing issues are left untouched.

    With ``refill_missing_grades`` an existing issue whose stored prize grades
    are empty is overwritten when the incoming draw carries grades. Mirror
    sources return numbers only, so official data must be able to fill them in.
    """
    if not draws:
        return 0

    game_keys = {_stringify(draw.get("game_key")).strip() for draw in draws}
    if len(game_keys) != 1 or not next(iter(game_keys)):
        raise ValueError("batched draws must share one non-empty game_key")

    issues = [_stringify(draw.get("issue")).strip() for draw in draws]
    if any(not issue for issue in issues):
        raise ValueError("issue must be non-empty")

    if any("draw_source" in draw for draw in draws):
        ensure_draw_source_column(connection)
    columns = _draw_columns(connection)
    can_refill = refill_missing_grades and "prizegrades_json" in columns
    has_source = "draw_source" in columns
    grades_sql = "prizegrades_json" if can_refill else "NULL"
    source_sql = "draw_source" if has_source else "''"
    placeholders = ", ".join("?" for _ in issues)
    stored_rows = {
        str(row[0]): (row[1], str(row[2] or ""))
        for row in connection.execute(
            f"SELECT issue, {grades_sql}, {source_sql} FROM draws "
            f"WHERE game_key = ? AND issue IN ({placeholders})",
            (next(iter(game_keys)), *issues),
        )
    }
    pending = [
        draw
        for draw, issue in zip(draws, issues, strict=True)
        if issue not in stored_rows
        or _incoming_should_replace(stored_rows[issue], draw, can_refill)
    ]
    upsert_draws(connection, pending)
    return len(pending)


def _extract_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        if "result" in payload:
            result = payload["result"]
            if isinstance(result, list):
                return result
            if isinstance(result, dict) and isinstance(result.get("list"), list):
                return result["list"]
            raise ValueError("unexpected result payload shape")
        if "data" in payload:
            data = payload["data"]
            if isinstance(data, list):
                return data
            raise ValueError("unexpected data payload shape")
    raise ValueError("unexpected payload shape")


def fetch_game_rows(
    game_key: str,
    page_size: int = 100,
    page_no: int = 1,
    client: httpx.Client | None = None,
) -> list[dict[str, Any]]:
    request_client = client or httpx.Client(timeout=20.0)
    should_close = client is None
    try:
        response = request_client.get(
            CW_API_URL,
            params={"name": game_key, "pageNo": page_no, "pageSize": page_size},
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )
        response.raise_for_status()
        return _extract_rows(response.json())
    finally:
        if should_close:
            request_client.close()


def _write_cwl_game(
    connection: sqlite3.Connection,
    game_key: str,
    page_size: int,
) -> int:
    rows = fetch_game_rows(game_key, page_size=page_size, page_no=1)
    draws = [normalize_api_row(game_key, row) for row in rows]
    return upsert_new_draws(connection, draws)


def crawl_cwl_games(
    games: list[str],
    *,
    page_size: int = 100,
    connection_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    normalized_games = [game.strip().lower() for game in games if game.strip()]
    if not normalized_games:
        normalized_games = ["ssq", "3d", "kl8"]

    result_rows: list[dict[str, Any]] = []
    failed_games: list[str] = []
    total_wrote = 0

    factory = connection_factory or connect_database
    with factory() as connection:
        for game_key in normalized_games:
            started_at = utc_now_iso()
            status = "success"
            error = ""
            wrote_count = 0
            try:
                wrote_count = run_with_one_retry(
                    connection,
                    lambda game_key=game_key: _write_cwl_game(
                        connection, game_key, page_size
                    ),
                )
            except Exception as exc:
                connection.rollback()
                status = "failed"
                error = str(exc)
                failed_games.append(game_key)
                wrote_count = 0
            finished_at = utc_now_iso()
            record_crawl_log(
                connection,
                provider="cwl",
                game_key=game_key,
                source="api",
                page_size=page_size,
                pages=1,
                wrote_count=wrote_count,
                status=status,
                error=error,
                started_at=started_at,
                finished_at=finished_at,
                duration_ms=duration_ms(started_at, finished_at),
            )
            connection.commit()
            result_rows.append(
                {
                    "game_key": game_key,
                    "status": status,
                    "wrote_count": wrote_count,
                    "error": error,
                }
            )
            total_wrote += wrote_count

    return {
        "provider": "cwl",
        "source": "api",
        "wrote_count": total_wrote,
        "failed_games": failed_games,
        "games": result_rows,
    }


def _parse_games(value: str) -> list[str]:
    return [game.strip() for game in value.split(",") if game.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch latest CWL draw notices.")
    parser.add_argument("--games", default="ssq,3d,qlc,kl8")
    parser.add_argument("--since-latest", action="store_true")
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--db-path", default=None)
    args = parser.parse_args(argv)

    db_path = Path(args.db_path) if args.db_path else None
    factory = (lambda: connect_database(db_path)) if db_path is not None else None
    result = crawl_cwl_games(
        _parse_games(args.games),
        page_size=args.page_size,
        connection_factory=factory,
    )

    for game in result["games"]:
        if game["status"] == "failed":
            print(f"{game['game_key']}: failed: {game['error']}", file=sys.stderr)
    print(f"wrote {result['wrote_count']} draws")
    if result["failed_games"]:
        print(f"failed games: {', '.join(result['failed_games'])}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
