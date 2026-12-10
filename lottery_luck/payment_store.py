"""按次付费订单的存取（本地 SQLite 与 Turso libSQL 通用）。

一笔订单的状态只会沿 pending → paid → used 前进；起盘失败时 used 可退回 paid。
“一笔 paid 订单”就是一次起盘资格。所有状态迁移都用带旧状态条件的 UPDATE，
再看影响行数判断是否抢到，从而在并发请求下不重复入账、不重复使用。
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

STATUS_PENDING = "pending"
STATUS_PAID = "paid"
STATUS_USED = "used"
MAX_CLAIM_ATTEMPTS = 5

CREATE_PAYMENT_ORDERS_SQL = """
CREATE TABLE IF NOT EXISTS payment_orders (
  order_no TEXT PRIMARY KEY,
  client_id TEXT NOT NULL,
  amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
  status TEXT NOT NULL CHECK (status IN ('pending', 'paid', 'used')),
  alipay_trade_no TEXT,
  created_at TEXT NOT NULL,
  paid_at TEXT,
  used_at TEXT,
  checked_at TEXT,
  updated_at TEXT NOT NULL,
  closed_at TEXT,
  refunded_at TEXT
)
"""

CREATE_PAYMENT_ORDERS_CLIENT_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_payment_orders_client_status
ON payment_orders (client_id, status, paid_at)
"""

CREATE_PREDICTION_RESULTS_SQL = """
CREATE TABLE IF NOT EXISTS prediction_results (
  order_no TEXT PRIMARY KEY,
  client_id TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL
)
"""

CREATE_PREDICTION_RESULTS_CLIENT_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_prediction_results_client_created
ON prediction_results (client_id, created_at)
"""

MAX_PREDICTION_RESULT_CHARS = 200_000

ORDER_COLUMNS = (
    "order_no, client_id, amount_cents, status, alipay_trade_no, "
    "created_at, paid_at, used_at, checked_at, closed_at, refunded_at"
)

_SCHEMA_LOCK = threading.Lock()
T = TypeVar("T")


def ensure_payment_orders_table(connection: Any) -> None:
    with _SCHEMA_LOCK:
        connection.execute(CREATE_PAYMENT_ORDERS_SQL)
        connection.execute(CREATE_PAYMENT_ORDERS_CLIENT_INDEX_SQL)
        connection.execute(CREATE_PREDICTION_RESULTS_SQL)
        connection.execute(CREATE_PREDICTION_RESULTS_CLIENT_INDEX_SQL)
        _add_payment_column(connection, "closed_at")
        _add_payment_column(connection, "refunded_at")
        connection.commit()


def _add_payment_column(connection: Any, name: str) -> None:
    """旧库没有关闭、退款时间。列已存在时忽略，避免每次启动报错。"""
    try:
        connection.execute(f"ALTER TABLE payment_orders ADD COLUMN {name} TEXT")
    except Exception as exc:
        if "duplicate column" not in str(exc).lower():
            raise


_SCHEMA_ERROR_MARKERS = ("no such table", "no such column")


def _is_schema_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in _SCHEMA_ERROR_MARKERS)


def _with_table(connection: Any, operation: Callable[[], T]) -> T:
    """首次使用时建表补列，再重试一次。

    线上旧表缺少后来加的列时报 no such column；serverless 冷启动不保证跑 lifespan，
    所以每个入口都要能自己迁移。libSQL 的异常类型不是 sqlite3 的，只能按消息识别。
    """
    try:
        return operation()
    except Exception as exc:
        if not _is_schema_error(exc):
            raise
    if getattr(connection, "in_transaction", False):
        connection.rollback()
    ensure_payment_orders_table(connection)
    return operation()


def _iso(moment: datetime | None) -> str:
    current = moment or datetime.now(timezone.utc)
    aware = current if current.tzinfo else current.replace(tzinfo=timezone.utc)
    return aware.astimezone(timezone.utc).isoformat(timespec="seconds")


def _row_to_order(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    keys = [column.strip() for column in ORDER_COLUMNS.split(",")]
    return {key: row[index] for index, key in enumerate(keys)}


def insert_order(
    connection: Any,
    *,
    order_no: str,
    client_id: str,
    amount_cents: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    created_at = _iso(now)

    def operation() -> None:
        connection.execute(
            """
            INSERT INTO payment_orders (
                order_no, client_id, amount_cents, status, created_at, updated_at
            ) VALUES (?, ?, ?, 'pending', ?, ?)
            """,
            (order_no, client_id, amount_cents, created_at, created_at),
        )
        connection.commit()

    _with_table(connection, operation)
    order = find_order(connection, order_no)
    if order is None:
        raise RuntimeError("payment order was not persisted")
    return order


def find_order(connection: Any, order_no: str) -> dict[str, Any] | None:
    def operation() -> Any:
        return connection.execute(
            f"SELECT {ORDER_COLUMNS} FROM payment_orders WHERE order_no = ?",
            (order_no,),
        ).fetchone()

    return _row_to_order(_with_table(connection, operation))


def mark_paid(
    connection: Any,
    order_no: str,
    *,
    trade_no: str,
    now: datetime | None = None,
) -> bool:
    """待付 → 已付未用。只有本次调用真正完成迁移才返回 True（幂等入账的关键）。"""
    stamp = _iso(now)

    def operation() -> int:
        cursor = connection.execute(
            """
            UPDATE payment_orders
            SET status = 'paid', alipay_trade_no = ?, paid_at = ?, updated_at = ?, closed_at = NULL
            WHERE order_no = ? AND status = 'pending' AND refunded_at IS NULL
            """,
            (trade_no, stamp, stamp, order_no),
        )
        connection.commit()
        return int(cursor.rowcount)

    return _with_table(connection, operation) == 1


def record_checked(connection: Any, order_no: str, *, now: datetime | None = None) -> None:
    stamp = _iso(now)

    def operation() -> None:
        connection.execute(
            "UPDATE payment_orders SET checked_at = ?, updated_at = ? WHERE order_no = ?",
            (stamp, stamp, order_no),
        )
        connection.commit()

    _with_table(connection, operation)


def count_available(connection: Any, client_id: str) -> int:
    def operation() -> Any:
        return connection.execute(
            "SELECT COUNT(*) FROM payment_orders WHERE client_id = ? AND status = 'paid' AND refunded_at IS NULL",
            (client_id,),
        ).fetchone()

    row = _with_table(connection, operation)
    return int(row[0]) if row is not None else 0


def _oldest_paid_order_no(connection: Any, client_id: str) -> str | None:
    row = connection.execute(
        """
        SELECT order_no FROM payment_orders
        WHERE client_id = ? AND status = 'paid' AND refunded_at IS NULL
        ORDER BY paid_at, order_no
        LIMIT 1
        """,
        (client_id,),
    ).fetchone()
    return str(row[0]) if row is not None else None


def _mark_used(connection: Any, order_no: str, stamp: str) -> bool:
    cursor = connection.execute(
        """
        UPDATE payment_orders
        SET status = 'used', used_at = ?, updated_at = ?
        WHERE order_no = ? AND status = 'paid' AND refunded_at IS NULL
        """,
        (stamp, stamp, order_no),
    )
    connection.commit()
    return int(cursor.rowcount) == 1


def claim_paid_order(
    connection: Any,
    client_id: str,
    *,
    now: datetime | None = None,
) -> str | None:
    """原子地消耗该 client 最早的一笔已付未用订单，返回订单号；没有可用资格返回 None。

    先选出候选，再用 `WHERE status = 'paid'` 的条件 UPDATE 抢占；影响行数为 0 说明被并发
    请求抢走，换下一笔重试，因此同一笔订单永远只会被一次起盘用掉。
    """
    stamp = _iso(now)

    def operation() -> str | None:
        for _ in range(MAX_CLAIM_ATTEMPTS):
            order_no = _oldest_paid_order_no(connection, client_id)
            if order_no is None:
                return None
            if _mark_used(connection, order_no, stamp):
                return order_no
        return None

    return _with_table(connection, operation)


def release_used_order(connection: Any, order_no: str, *, now: datetime | None = None) -> bool:
    """起盘失败时把资格退回：已用 → 已付未用。"""
    stamp = _iso(now)

    def operation() -> int:
        cursor = connection.execute(
            """
            UPDATE payment_orders
            SET status = 'paid', used_at = NULL, updated_at = ?
            WHERE order_no = ? AND status = 'used' AND refunded_at IS NULL
            """,
            (stamp, order_no),
        )
        connection.commit()
        return int(cursor.rowcount)

    return _with_table(connection, operation) == 1


def mark_refunded(connection: Any, order_no: str, *, now: datetime | None = None) -> bool:
    """已支付或已使用的订单收到退款关闭。退过的再次标记也算成功。"""
    return _stamp_column(
        connection,
        order_no,
        column="refunded_at",
        where="status IN ('paid', 'used')",
        now=now,
    )


def mark_closed(connection: Any, order_no: str, *, now: datetime | None = None) -> bool:
    """待付订单超时或被支付宝关闭。已关闭再次标记也算成功。"""
    return _stamp_column(
        connection,
        order_no,
        column="closed_at",
        where="status = 'pending' AND refunded_at IS NULL",
        now=now,
    )


def _stamp_column(
    connection: Any,
    order_no: str,
    *,
    column: str,
    where: str,
    now: datetime | None,
) -> bool:
    if column not in {"closed_at", "refunded_at"}:
        raise ValueError("unsupported payment timestamp")
    stamp = _iso(now)

    def operation() -> bool:
        cursor = connection.execute(
            f"""
            UPDATE payment_orders
            SET {column} = ?, updated_at = ?
            WHERE order_no = ? AND {where} AND {column} IS NULL
            """,
            (stamp, stamp, order_no),
        )
        connection.commit()
        if int(cursor.rowcount) == 1:
            return True
        current = find_order(connection, order_no)
        return current is not None and bool(current.get(column))

    return _with_table(connection, operation)


def list_orders(connection: Any, *, limit: int = 50) -> list[dict[str, Any]]:
    safe_limit = min(max(int(limit), 1), 100)

    def operation() -> list[Any]:
        return connection.execute(
            f"""
            SELECT {ORDER_COLUMNS} FROM payment_orders
            ORDER BY created_at DESC, order_no DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()

    return [order for row in _with_table(connection, operation) if (order := _row_to_order(row))]


def list_stale_pending_orders(
    connection: Any,
    *,
    created_before: str,
    limit: int = 40,
    after: tuple[str, str] | None = None,
) -> list[dict[str, Any]]:
    """按 (created_at, order_no) 升序分页；after 是上一页最后一笔，用于跳过本轮已查过的订单。"""
    safe_limit = min(max(int(limit), 1), 100)
    after_created, after_order_no = after if after is not None else ("", "")

    def operation() -> list[Any]:
        return connection.execute(
            f"""
            SELECT {ORDER_COLUMNS} FROM payment_orders
            WHERE status = 'pending' AND closed_at IS NULL AND refunded_at IS NULL
              AND created_at <= ?
              AND (created_at > ? OR (created_at = ? AND order_no > ?))
            ORDER BY created_at, order_no
            LIMIT ?
            """,
            (created_before, after_created, after_created, after_order_no, safe_limit),
        ).fetchall()

    return [order for row in _with_table(connection, operation) if (order := _row_to_order(row))]


def save_prediction_result(
    connection: Any,
    *,
    order_no: str,
    client_id: str,
    payload: dict[str, Any],
    now: datetime | None = None,
) -> bool:
    """把一次成功起盘的结果按订单号记下。同一订单重复写入且归属一致时视为已保存。"""
    encoded = _prediction_payload_json(payload)
    if encoded is None:
        return False
    stamp = _iso(now)

    def operation() -> bool:
        try:
            connection.execute(
                """
                INSERT INTO prediction_results (order_no, client_id, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (order_no, client_id, encoded, stamp),
            )
            connection.commit()
            return True
        except sqlite3.IntegrityError:
            if getattr(connection, "in_transaction", False):
                connection.rollback()
        existing = find_prediction_result(connection, order_no)
        return existing is not None and existing["client_id"] == client_id

    return _with_table(connection, operation)


def find_prediction_result(connection: Any, order_no: str) -> dict[str, Any] | None:
    def operation() -> Any:
        return connection.execute(
            """
            SELECT order_no, client_id, payload_json, created_at
            FROM prediction_results WHERE order_no = ?
            """,
            (order_no,),
        ).fetchone()

    return _result_from_row(_with_table(connection, operation))


def rebind_paid_order(
    connection: Any,
    *,
    order_no: str,
    client_id: str,
    trade_suffix: str = "",
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """把已支付或已使用的订单转到当前浏览器。未支付、不存在、交易号尾号不对都返回 None。"""
    order = find_order(connection, order_no)
    if order is None or order["status"] not in {STATUS_PAID, STATUS_USED}:
        return None
    if not _trade_suffix_matches(order.get("alipay_trade_no"), trade_suffix):
        return None
    if not _move_order_owner(connection, order_no, client_id, now):
        return None
    return find_order(connection, order_no)


def _trade_suffix_matches(trade_no: Any, trade_suffix: str) -> bool:
    suffix = str(trade_suffix or "").strip()
    if not suffix:
        return True
    if not re.fullmatch(r"\d{4,8}", suffix):
        return False
    return str(trade_no or "").endswith(suffix)


def _move_order_owner(connection: Any, order_no: str, client_id: str, now: datetime | None) -> bool:
    stamp = _iso(now)

    def operation() -> bool:
        connection.execute("BEGIN IMMEDIATE")
        try:
            cursor = connection.execute(
                """
                UPDATE payment_orders
                SET client_id = ?, updated_at = ?
                WHERE order_no = ? AND status IN ('paid', 'used')
                  AND refunded_at IS NULL AND closed_at IS NULL
                """,
                (client_id, stamp, order_no),
            )
            if int(cursor.rowcount) != 1:
                connection.rollback()
                return False
            connection.execute(
                "UPDATE prediction_results SET client_id = ? WHERE order_no = ?",
                (client_id, order_no),
            )
            connection.commit()
            return True
        except Exception:
            connection.rollback()
            raise

    return _with_table(connection, operation)


def latest_prediction_order_no(connection: Any, client_id: str) -> str | None:
    def operation() -> Any:
        return connection.execute(
            """
            SELECT order_no FROM prediction_results
            WHERE client_id = ?
            ORDER BY created_at DESC, order_no DESC
            LIMIT 1
            """,
            (client_id,),
        ).fetchone()

    row = _with_table(connection, operation)
    return str(row[0]) if row is not None else None


def _prediction_payload_json(payload: dict[str, Any]) -> str | None:
    try:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return None
    if len(encoded) > MAX_PREDICTION_RESULT_CHARS:
        return None
    return encoded


def _result_from_row(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        payload = json.loads(row[2])
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return {
        "order_no": row[0],
        "client_id": row[1],
        "payload": payload,
        "created_at": row[3],
    }
