"""每日一次的支付对账：一次要清完一天的积压，不被卡住的订单挡住，不超出函数时限。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from lottery_luck import alipay, payments
from lottery_luck.alipay import TradeRecord
from lottery_luck.repository import LotteryRepository

NOW = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)
CLIENT = "client-aaaaaaaa-0001"
SETTINGS = SimpleNamespace(alipay=None)


@pytest.fixture()
def repo(tmp_path):
    return LotteryRepository(tmp_path / "reconcile.sqlite")


def _seed(repo, count: int, *, age: timedelta, step: timedelta = timedelta(seconds=1)) -> list[str]:
    numbers = []
    for index in range(count):
        created = NOW - age + step * index
        order_no = f"LL{created:%Y%m%d%H%M%S}{index:012x}"
        repo.create_payment_order(order_no=order_no, client_id=CLIENT, amount_cents=100, now=created)
        numbers.append(order_no)
    return numbers


def _not_found(*_args, **_kwargs):
    raise alipay.AlipayTradeNotFound("trade not exist")


def _pending(repo, order_no) -> bool:
    order = repo.get_payment_order(order_no)
    return order["status"] == "pending" and not order.get("closed_at")


def test_daily_run_clears_a_backlog_larger_than_one_page(repo, monkeypatch):
    numbers = _seed(repo, 150, age=timedelta(hours=23))
    monkeypatch.setattr(alipay, "query_trade", _not_found)

    summary = payments.reconcile_pending_orders(repo, SETTINGS, None, NOW)

    assert summary["checked"] == 150
    assert summary["closed"] == 150
    assert summary["truncated"] is False
    assert not any(_pending(repo, number) for number in numbers)


def test_stuck_orders_at_the_head_do_not_block_later_ones(repo, monkeypatch):
    stuck = set(_seed(repo, 120, age=timedelta(hours=30)))
    later = _seed(repo, 10, age=timedelta(hours=2))

    def query(_config, _transport, order_no, *, now):
        if order_no in stuck:
            raise alipay.AlipayGatewayError("gateway timeout")
        raise alipay.AlipayTradeNotFound("trade not exist")

    monkeypatch.setattr(alipay, "query_trade", query)

    summary = payments.reconcile_pending_orders(repo, SETTINGS, None, NOW)

    assert summary["skipped"] == 120
    assert summary["closed"] == 10
    assert not any(_pending(repo, number) for number in later)


def test_run_stops_before_the_function_time_limit(repo, monkeypatch):
    _seed(repo, 100, age=timedelta(hours=5))
    elapsed = {"seconds": 0.0}

    def slow_query(*_args, **_kwargs):
        elapsed["seconds"] += alipay.GATEWAY_TIMEOUT_SECONDS
        raise alipay.AlipayGatewayError("gateway timeout")

    monkeypatch.setattr(alipay, "query_trade", slow_query)

    summary = payments.reconcile_pending_orders(
        repo, SETTINGS, None, NOW, clock=lambda: elapsed["seconds"]
    )

    assert summary["truncated"] is True
    assert elapsed["seconds"] <= payments.RECONCILE_TIME_BUDGET_SECONDS
    assert payments.RECONCILE_TIME_BUDGET_SECONDS < 300
    assert summary["checked"] == int(payments.RECONCILE_TIME_BUDGET_SECONDS // alipay.GATEWAY_TIMEOUT_SECONDS)


def test_old_orders_are_covered_and_fresh_ones_left_alone(repo, monkeypatch):
    week_old = _seed(repo, 1, age=timedelta(days=7))[0]
    day_old = _seed(repo, 1, age=timedelta(hours=25))[0]
    fresh = _seed(repo, 1, age=timedelta(minutes=20))[0]
    just_created = _seed(repo, 1, age=timedelta(minutes=5))[0]

    def waiting(_config, _transport, order_no, *, now):
        return TradeRecord(
            out_trade_no=order_no, trade_no="", trade_status="WAIT_BUYER_PAY", total_amount_cents=100
        )

    monkeypatch.setattr(alipay, "query_trade", waiting)

    summary = payments.reconcile_pending_orders(repo, SETTINGS, None, NOW)

    assert summary["checked"] == 3
    assert summary["closed"] == 2
    assert not _pending(repo, week_old)
    assert not _pending(repo, day_old)
    assert _pending(repo, fresh)
    assert _pending(repo, just_created)


def test_store_pages_stale_orders_after_a_cursor(repo):
    numbers = _seed(repo, 5, age=timedelta(hours=3))
    cutoff = NOW.isoformat(timespec="seconds")

    first = repo.list_stale_pending_orders(cutoff, limit=2)
    rest = repo.list_stale_pending_orders(
        cutoff, limit=10, after=(first[-1]["created_at"], first[-1]["order_no"])
    )

    assert [order["order_no"] for order in first] == numbers[:2]
    assert [order["order_no"] for order in rest] == numbers[2:]
