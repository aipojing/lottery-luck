"""线上 payment_orders 是基线 2574a0d 建的旧表（没有 closed_at、refunded_at，也没有
prediction_results）。不经过 lifespan 时，支付链路第一次调用也必须能自己补列补表。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import pytest
from alipay_fakes import (
    FakeAlipayGateway,
    KeySet,
    generate_key,
    signed_notification,
    trade_not_exist_node,
)
from fastapi.testclient import TestClient

from lottery_luck import payment_store
from lottery_luck.api import app, get_repository
from lottery_luck.payment_routes import get_alipay_transport
from lottery_luck.repository import LotteryRepository

CLIENT = "client-legacy-0001"
NOW = datetime(2026, 12, 8, 4, 0, 0, tzinfo=timezone.utc)

# 与 `git show 2574a0d:lottery_luck/payment_store.py` 的建表语句一致。
BASELINE_PAYMENT_ORDERS_SQL = """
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
  updated_at TEXT NOT NULL
)
"""
BASELINE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_payment_orders_client_status
ON payment_orders (client_id, status, paid_at)
"""
LEGACY_ROWS = (
    ("LL20261201000000aaaaaaaaaaaa", CLIENT, 100, "paid", "2026120122001400000000000011",
     "2026-12-01T00:00:00+00:00", "2026-12-01T00:01:00+00:00", None, None, "2026-12-01T00:01:00+00:00"),
    ("LL20261201000000bbbbbbbbbbbb", CLIENT, 100, "used", "2026120122001400000000000012",
     "2026-12-01T00:00:00+00:00", "2026-12-01T00:01:00+00:00", "2026-12-01T00:02:00+00:00",
     None, "2026-12-01T00:02:00+00:00"),
    ("LL20261201000000cccccccccccc", "client-legacy-0002", 100, "pending", None,
     "2026-12-01T00:00:00+00:00", None, None, None, "2026-12-01T00:00:00+00:00"),
)
LEGACY_COLUMNS = (
    "order_no, client_id, amount_cents, status, alipay_trade_no, "
    "created_at, paid_at, used_at, checked_at, updated_at"
)


@pytest.fixture(scope="module")
def keys() -> KeySet:
    return KeySet(app_key=generate_key(), alipay_key=generate_key())


@pytest.fixture()
def legacy_db(tmp_path):
    path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute(BASELINE_PAYMENT_ORDERS_SQL)
        connection.execute(BASELINE_INDEX_SQL)
        connection.executemany(
            f"INSERT INTO payment_orders ({LEGACY_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            LEGACY_ROWS,
        )
    return path


@pytest.fixture()
def repo(legacy_db):
    return LotteryRepository(legacy_db)


@pytest.fixture()
def client(repo, keys, monkeypatch):
    for name, value in keys.env().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("LOTTERY_LUCK_PAYMENT_ENABLED", "true")
    monkeypatch.setenv("LOTTERY_LUCK_PAYMENT_NOTIFY_BASE_URL", "https://api.example.com/")
    monkeypatch.setenv("LOTTERY_LUCK_PAYMENT_RETURN_URL", "https://cp.example.com/")
    monkeypatch.setenv("CRON_SECRET", "cron-test-secret")
    monkeypatch.delenv("LOTTERY_LUCK_PREDICT_PRICE_CENTS", raising=False)
    monkeypatch.delenv("ALIPAY_SELLER_ID", raising=False)
    monkeypatch.delenv("ALIPAY_GATEWAY_URL", raising=False)
    gateway = FakeAlipayGateway(keys)
    app.dependency_overrides[get_repository] = lambda: repo
    app.dependency_overrides[get_alipay_transport] = lambda: gateway
    try:
        # 不用 `with TestClient(app)`：lifespan 不执行，模拟 serverless 冷启动直接进路由。
        yield TestClient(app), gateway
    finally:
        app.dependency_overrides.pop(get_repository, None)
        app.dependency_overrides.pop(get_alipay_transport, None)


def _legacy_rows(path) -> list[tuple]:
    with sqlite3.connect(path) as connection:
        return connection.execute(
            f"SELECT {LEGACY_COLUMNS} FROM payment_orders WHERE order_no IN (?, ?, ?) ORDER BY order_no",
            tuple(row[0] for row in LEGACY_ROWS),
        ).fetchall()


def _headers(client_id: str = CLIENT) -> dict[str, str]:
    return {"X-Lottery-Client-Id": client_id}


def test_status_on_legacy_table_works_and_keeps_rows(client, legacy_db):
    http, _ = client
    response = http.get("/api/payments/status", headers=_headers())
    assert response.status_code == 200, response.text
    assert response.json()["available_credits"] == 1
    assert _legacy_rows(legacy_db) == sorted(LEGACY_ROWS)


def test_create_order_on_legacy_table(client, legacy_db):
    http, _ = client
    response = http.post("/api/payments/orders", headers=_headers())
    assert response.status_code == 201, response.text
    assert _legacy_rows(legacy_db) == sorted(LEGACY_ROWS)


def test_notify_settles_on_legacy_table(client, keys, repo, legacy_db):
    http, _ = client
    order_no = LEGACY_ROWS[2][0]
    params = signed_notification(keys, out_trade_no=order_no)
    response = http.post(
        "/api/payments/alipay/notify",
        content=urlencode(params),
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
    )
    assert response.text == "success"
    assert repo.get_payment_order(order_no)["status"] == "paid"


def test_claim_on_legacy_table(repo, legacy_db):
    assert repo.claim_prediction_credit(CLIENT, now=NOW) == LEGACY_ROWS[0][0]
    assert repo.get_payment_order(LEGACY_ROWS[0][0])["status"] == "used"


def test_release_and_result_on_legacy_table(repo):
    assert repo.release_prediction_credit(LEGACY_ROWS[1][0], now=NOW)
    assert repo.claim_prediction_credit(CLIENT, now=NOW) == LEGACY_ROWS[0][0]
    assert repo.save_prediction_result(LEGACY_ROWS[0][0], CLIENT, {"numbers": [1]}, now=NOW)
    assert repo.latest_prediction_order_no(CLIENT) == LEGACY_ROWS[0][0]


def test_reconcile_first_call_on_legacy_table(client, legacy_db, repo):
    http, gateway = client
    gateway.nodes["alipay.trade.query"] = trade_not_exist_node(LEGACY_ROWS[2][0])
    response = http.get(
        "/api/cron/reconcile-payments",
        headers={"Authorization": "Bearer cron-test-secret"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True
    assert response.json()["closed"] == 1
    assert repo.get_payment_order(LEGACY_ROWS[2][0])["closed_at"]


READ_ONLY_CALLS = [
    lambda repo: repo.get_payment_order(LEGACY_ROWS[0][0]),
    lambda repo: repo.available_prediction_credits(CLIENT),
    lambda repo: repo.list_payment_orders(10),
    lambda repo: repo.list_stale_pending_orders((NOW + timedelta(days=1)).isoformat()),
    lambda repo: repo.get_prediction_result(LEGACY_ROWS[1][0]),
    lambda repo: repo.latest_prediction_order_no(CLIENT),
]
WRITING_CALLS = [
    lambda repo: repo.mark_payment_order_paid(LEGACY_ROWS[2][0], trade_no="T-1", now=NOW),
    lambda repo: repo.mark_payment_order_refunded(LEGACY_ROWS[0][0], now=NOW),
    lambda repo: repo.mark_payment_order_closed(LEGACY_ROWS[2][0], now=NOW),
    lambda repo: repo.rebind_payment_order(
        order_no=LEGACY_ROWS[1][0], client_id="client-legacy-0009", trade_suffix="000012", now=NOW
    ),
]


def _payment_columns(path) -> set[str]:
    with sqlite3.connect(path) as connection:
        return {row[1] for row in connection.execute("PRAGMA table_info(payment_orders)")}


@pytest.mark.parametrize("call", READ_ONLY_CALLS)
def test_read_entry_points_migrate_a_legacy_table_without_touching_rows(repo, legacy_db, call):
    call(repo)
    assert _legacy_rows(legacy_db) == sorted(LEGACY_ROWS)
    assert {"closed_at", "refunded_at"} <= _payment_columns(legacy_db)


@pytest.mark.parametrize("call", WRITING_CALLS)
def test_write_entry_points_succeed_on_a_legacy_table(repo, legacy_db, call):
    assert call(repo)
    assert {"closed_at", "refunded_at", "rebound_at", "recover_failures"} <= _payment_columns(legacy_db)


def test_lifespan_migrates_payment_table_even_when_payment_is_off(legacy_db, monkeypatch):
    monkeypatch.delenv("LOTTERY_LUCK_PAYMENT_ENABLED", raising=False)
    calls = []
    original = payment_store.ensure_payment_orders_table

    def tracking(connection):
        calls.append(True)
        return original(connection)

    monkeypatch.setattr(payment_store, "ensure_payment_orders_table", tracking)
    monkeypatch.setattr(
        "lottery_luck.api.LotteryRepository", lambda: LotteryRepository(legacy_db)
    )
    with TestClient(app):
        pass
    assert calls
