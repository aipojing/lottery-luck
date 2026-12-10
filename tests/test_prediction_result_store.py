"""起盘结果按订单号落库：重复写入以最新为准；Turso 上主键冲突不能变成异常。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

from lottery_luck import payment_store

ORDER_NO = "LL20261208000000aaaaaaaaaaaa"
CLIENT = "client-result-0001"
OTHER = "client-result-0002"
NOW = datetime(2026, 12, 8, 4, 0, 0, tzinfo=timezone.utc)


class LibsqlLikeConnection:
    """像 libSQL 一样：约束冲突抛的不是 sqlite3.IntegrityError。"""

    def __init__(self, inner: sqlite3.Connection) -> None:
        self._inner = inner

    @property
    def in_transaction(self) -> bool:
        return self._inner.in_transaction

    def execute(self, sql, parameters=()):
        try:
            return self._inner.execute(sql, parameters)
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"SQLITE_CONSTRAINT: {exc}") from None

    def commit(self) -> None:
        self._inner.commit()

    def rollback(self) -> None:
        self._inner.rollback()


@pytest.fixture(params=["sqlite", "libsql-like"])
def connection(tmp_path, request):
    inner = sqlite3.connect(tmp_path / "results.sqlite")
    payment_store.ensure_payment_orders_table(inner)
    yield inner if request.param == "sqlite" else LibsqlLikeConnection(inner)
    inner.close()


def _save(connection, client_id, payload):
    return payment_store.save_prediction_result(
        connection, order_no=ORDER_NO, client_id=client_id, payload=payload, now=NOW
    )


def test_second_save_for_the_same_client_succeeds_and_keeps_the_latest(connection):
    assert _save(connection, CLIENT, {"numbers": [1]})
    assert _save(connection, CLIENT, {"numbers": [2]})

    stored = payment_store.find_prediction_result(connection, ORDER_NO)
    assert stored["payload"] == {"numbers": [2]}
    assert stored["client_id"] == CLIENT


def test_save_for_another_client_fails_and_keeps_the_owner_result(connection):
    assert _save(connection, CLIENT, {"numbers": [1]})

    assert _save(connection, OTHER, {"numbers": [9]}) is False

    stored = payment_store.find_prediction_result(connection, ORDER_NO)
    assert stored["payload"] == {"numbers": [1]}
    assert stored["client_id"] == CLIENT
