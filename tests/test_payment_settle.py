"""入账结算：写库失败时不能对支付宝回 success，第二笔付款不能无限重试。"""

from __future__ import annotations

from datetime import datetime, timezone

from lottery_luck.alipay import TradeRecord
from lottery_luck.payments import settle_trade

NOW = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)
ORDER_NO = "LL20261209000000abcdef123456"
TRADE_NO = "2026120922001400000000000001"


class _Repo:
    def __init__(self, order: dict, *, marked: bool) -> None:
        self.order = dict(order)
        self.marked = marked
        self.mark_calls = 0

    def mark_payment_order_paid(self, order_no: str, *, trade_no: str, now: datetime) -> bool:
        self.mark_calls += 1
        assert order_no == self.order["order_no"]
        assert trade_no == TRADE_NO
        assert now == NOW
        if not self.marked:
            return False
        self.order = {**self.order, "status": "paid", "alipay_trade_no": trade_no}
        return True

    def get_payment_order(self, order_no: str) -> dict | None:
        if order_no != self.order["order_no"]:
            return None
        return dict(self.order)


def _record(trade_no: str = TRADE_NO, cents: int = 100) -> TradeRecord:
    return TradeRecord(
        out_trade_no=ORDER_NO,
        trade_no=trade_no,
        trade_status="TRADE_SUCCESS",
        total_amount_cents=cents,
    )


def _order(**overrides) -> dict:
    order = {
        "order_no": ORDER_NO,
        "amount_cents": 100,
        "status": "pending",
        "alipay_trade_no": None,
    }
    order.update(overrides)
    return order


def test_settle_returns_false_when_mark_fails_and_order_stays_pending():
    repo = _Repo(_order(), marked=False)

    assert settle_trade(repo, _order(), _record(), NOW) is False
    assert repo.mark_calls == 1
    assert repo.order["status"] == "pending"


def test_settle_returns_true_when_the_order_is_already_paid_with_the_same_trade():
    repo = _Repo(_order(status="paid", alipay_trade_no=TRADE_NO), marked=False)

    assert settle_trade(repo, _order(), _record(), NOW) is True


def test_settle_returns_true_for_a_second_payment_so_alipay_stops_retrying():
    repo = _Repo(_order(status="paid", alipay_trade_no="2026120922001400000000000002"), marked=False)

    assert settle_trade(repo, _order(status="paid"), _record(), NOW) is True


def test_settle_returns_true_when_mark_succeeds():
    repo = _Repo(_order(), marked=True)

    assert settle_trade(repo, _order(), _record(), NOW) is True
    assert repo.order["status"] == "paid"
    assert repo.order["alipay_trade_no"] == TRADE_NO
