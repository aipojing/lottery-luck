"""按次付费接口：下单、查单结算、异步通知、资格查询。全部使用假网关与临时库。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import pytest
from alipay_fakes import (
    TEST_APP_ID,
    TEST_SELLER_ID,
    FakeAlipayGateway,
    KeySet,
    generate_key,
    query_params_of,
    signed_notification,
    trade_not_exist_node,
    trade_query_node,
)
from fastapi.testclient import TestClient

from lottery_luck.api import app, get_repository
from lottery_luck.payment_routes import get_alipay_transport
from lottery_luck.repository import LotteryRepository

CLIENT = "client-aaaaaaaa-0001"
OTHER_CLIENT = "client-bbbbbbbb-0002"
NOTIFY_PATH = "/api/payments/alipay/notify"


@pytest.fixture(scope="module")
def keys() -> KeySet:
    return KeySet(app_key=generate_key(), alipay_key=generate_key())


@pytest.fixture()
def repo(tmp_path):
    return LotteryRepository(tmp_path / "payments.sqlite")


@pytest.fixture()
def gateway(keys):
    return FakeAlipayGateway(keys)


@pytest.fixture()
def payment_env(monkeypatch, keys):
    for name, value in keys.env().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("LOTTERY_LUCK_PAYMENT_ENABLED", "true")
    monkeypatch.setenv("LOTTERY_LUCK_PAYMENT_NOTIFY_BASE_URL", "https://api.example.com/")
    monkeypatch.setenv("LOTTERY_LUCK_PAYMENT_RETURN_URL", "https://cp.example.com/")
    monkeypatch.delenv("LOTTERY_LUCK_PREDICT_PRICE_CENTS", raising=False)
    monkeypatch.delenv("ALIPAY_SELLER_ID", raising=False)
    monkeypatch.delenv("ALIPAY_GATEWAY_URL", raising=False)


@pytest.fixture()
def client(repo, gateway, payment_env):
    app.dependency_overrides[get_repository] = lambda: repo
    app.dependency_overrides[get_alipay_transport] = lambda: gateway
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_repository, None)
        app.dependency_overrides.pop(get_alipay_transport, None)


def _create(client, client_id=CLIENT):
    response = client.post("/api/payments/orders", headers={"X-Lottery-Client-Id": client_id})
    assert response.status_code == 201, response.text
    return response.json()


def _get(client, order_no, client_id=CLIENT):
    return client.get(
        f"/api/payments/orders/{order_no}", headers={"X-Lottery-Client-Id": client_id}
    )


def _notify(client, params):
    return client.post(
        NOTIFY_PATH,
        content=urlencode(params),
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
    )


def _status_of(repo, order_no):
    with sqlite3.connect(repo.db_path) as connection:
        row = connection.execute(
            "SELECT status, alipay_trade_no FROM payment_orders WHERE order_no = ?", (order_no,)
        ).fetchone()
    return row


# ---------------------------------------------------------------- 开关


def test_payment_routes_are_hidden_when_disabled(monkeypatch, repo):
    monkeypatch.delenv("LOTTERY_LUCK_PAYMENT_ENABLED", raising=False)
    app.dependency_overrides[get_repository] = lambda: repo
    try:
        plain = TestClient(app)
        headers = {"X-Lottery-Client-Id": CLIENT}
        assert plain.post("/api/payments/orders", headers=headers).status_code == 404
        assert plain.get("/api/payments/orders/LL000000000000", headers=headers).status_code == 404
        assert plain.post("/api/payments/recover", json={"order_no": "LL000000000000"}, headers=headers).status_code == 404
        notify = plain.post(NOTIFY_PATH, content="a=b")
        assert notify.status_code == 503
        assert notify.text == "fail"
        status = plain.get("/api/payments/status", headers=headers)
    finally:
        app.dependency_overrides.pop(get_repository, None)
    assert status.status_code == 200
    assert status.json()["enabled"] is False


def test_status_reports_price_and_credits(client):
    response = client.get("/api/payments/status", headers={"X-Lottery-Client-Id": CLIENT})
    assert response.status_code == 200
    assert response.json() == {
        "enabled": True,
        "price_cents": 100,
        "price_yuan": "1.00",
        "available_credits": 0,
        "recoverable_order_no": None,
    }
    assert response.headers["cache-control"] == "no-store"


def test_price_comes_from_environment(client, monkeypatch):
    monkeypatch.setenv("LOTTERY_LUCK_PREDICT_PRICE_CENTS", "250")
    body = _create(client)
    assert body["order"]["amount_cents"] == 250
    assert body["order"]["amount_yuan"] == "2.50"
    assert '"total_amount":"2.50"' in query_params_of(body["pay_url"])["biz_content"]


@pytest.mark.parametrize("price", ["0", "-1", "1.5", "abc", "100001"])
def test_invalid_price_configuration_fails_closed(client, monkeypatch, price):
    monkeypatch.setenv("LOTTERY_LUCK_PREDICT_PRICE_CENTS", price)
    response = client.post("/api/payments/orders", headers={"X-Lottery-Client-Id": CLIENT})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "PAYMENT_UNAVAILABLE"


def test_missing_alipay_configuration_is_503_without_leaking(client, monkeypatch):
    monkeypatch.delenv("ALIPAY_PRIVATE_KEY")
    response = client.post("/api/payments/orders", headers={"X-Lottery-Client-Id": CLIENT})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "PAYMENT_UNAVAILABLE"
    assert "ALIPAY" not in response.text


# ---------------------------------------------------------------- 下单


def test_create_order_returns_signed_page_pay_link(client, repo):
    body = _create(client)

    order = body["order"]
    assert order["status"] == "pending"
    assert order["amount_cents"] == 100
    assert order["order_no"].startswith("LL")
    params = query_params_of(body["pay_url"])
    assert params["method"] == "alipay.trade.page.pay"
    assert params["app_id"] == TEST_APP_ID
    assert params["notify_url"] == "https://api.example.com/api/payments/alipay/notify"
    assert params["return_url"] == f"https://cp.example.com/?payment_order={order['order_no']}"
    assert '"product_code":"FAST_INSTANT_TRADE_PAY"' in params["biz_content"]
    assert _status_of(repo, order["order_no"]) == ("pending", None)


def test_create_order_requires_valid_client_id(client):
    assert client.post("/api/payments/orders").status_code == 400
    bad = client.post("/api/payments/orders", headers={"X-Lottery-Client-Id": "x" * 200})
    assert bad.status_code == 400
    short = client.post("/api/payments/orders", headers={"X-Lottery-Client-Id": "ab"})
    assert short.status_code == 400
    shared = client.post("/api/payments/orders", headers={"X-Lottery-Client-Id": "client-session"})
    assert shared.status_code == 400


def test_create_order_is_rate_limited(client):
    statuses = [
        client.post("/api/payments/orders", headers={"X-Lottery-Client-Id": CLIENT}).status_code
        for _ in range(25)
    ]
    assert statuses.count(201) == 20
    assert statuses[-1] == 429


def test_order_numbers_are_unique(client):
    numbers = {_create(client)["order"]["order_no"] for _ in range(5)}
    assert len(numbers) == 5


# ---------------------------------------------------------------- 查单


def test_get_order_of_another_client_is_not_found(client, gateway):
    order_no = _create(client)["order"]["order_no"]
    response = _get(client, order_no, client_id=OTHER_CLIENT)
    assert response.status_code == 404
    assert gateway.calls == []


def test_get_order_rejects_malformed_order_no(client):
    assert _get(client, "bad!order").status_code == 404


def test_get_pending_order_settles_when_alipay_confirms_payment(client, gateway, repo):
    order_no = _create(client)["order"]["order_no"]
    gateway.nodes["alipay.trade.query"] = trade_query_node(order_no)

    response = _get(client, order_no)

    assert response.status_code == 200
    assert response.json()["order"]["status"] == "paid"
    assert response.json()["payment_confirmed"] == "paid"
    assert response.json()["available_credits"] == 1
    assert _status_of(repo, order_no) == ("paid", "2026120822001400000000000002")
    assert response.headers["cache-control"] == "no-store"


def test_trade_not_exist_before_payment_does_not_settle(client, gateway, repo):
    order_no = _create(client)["order"]["order_no"]
    gateway.nodes["alipay.trade.query"] = trade_not_exist_node(order_no)

    response = _get(client, order_no)

    assert response.status_code == 200
    assert response.json()["order"]["status"] == "pending"
    # 买家可能还停在收银台上：支付有效期内不说“未支付可重新发起”。
    assert response.json()["payment_confirmed"] == "unknown"
    assert response.json()["available_credits"] == 0
    assert _status_of(repo, order_no) == ("pending", None)


def test_trade_not_exist_after_the_payment_window_is_unpaid(client, gateway, repo):
    order_no = _create(client)["order"]["order_no"]
    _age_order(repo, order_no, "2020-01-01T00:00:00+00:00")
    gateway.nodes["alipay.trade.query"] = trade_not_exist_node(order_no)

    response = _get(client, order_no)

    assert response.json()["payment_confirmed"] == "unpaid"
    assert _status_of(repo, order_no) == ("pending", None)


@pytest.mark.parametrize(
    "fields",
    [
        {"total_amount": "0.01"},
        {"trade_status": "WAIT_BUYER_PAY"},
        {"trade_status": "TRADE_CLOSED"},
        {"trans_currency": "USD"},
        {"trade_no": ""},
    ],
)
def test_query_that_does_not_prove_full_payment_does_not_settle(client, gateway, repo, fields):
    order_no = _create(client)["order"]["order_no"]
    gateway.nodes["alipay.trade.query"] = trade_query_node(order_no, **fields)

    body = _get(client, order_no).json()
    assert body["order"]["status"] == "pending"
    expected = "unpaid" if fields.get("trade_status") == "TRADE_CLOSED" else "unknown"
    assert body["payment_confirmed"] == expected
    assert _status_of(repo, order_no)[0] == "pending"


def test_query_with_forged_signature_does_not_settle(client, gateway, repo, keys):
    order_no = _create(client)["order"]["order_no"]
    forged = FakeAlipayGateway(KeySet(app_key=keys.app_key, alipay_key=generate_key()))
    gateway.raw_bodies["alipay.trade.query"] = forged.signed_body(
        "alipay.trade.query", trade_query_node(order_no)
    )

    response = _get(client, order_no)

    assert response.status_code == 200
    assert response.json()["order"]["status"] == "pending"
    assert response.json()["payment_confirmed"] == "unknown"
    assert _status_of(repo, order_no)[0] == "pending"


def test_query_gateway_failure_keeps_order_pending(client, gateway):
    order_no = _create(client)["order"]["order_no"]
    gateway.raw_bodies["alipay.trade.query"] = "not json"
    response = _get(client, order_no)
    assert response.status_code == 200
    assert response.json()["order"]["status"] == "pending"
    assert response.json()["payment_confirmed"] == "unknown"


def test_query_is_throttled_between_polls(client, gateway):
    order_no = _create(client)["order"]["order_no"]
    gateway.nodes["alipay.trade.query"] = trade_not_exist_node(order_no)
    first = _get(client, order_no)
    second = _get(client, order_no)
    assert first.json()["payment_confirmed"] == "unknown"
    assert second.json()["payment_confirmed"] == "unknown"
    assert len([c for c in gateway.calls if c["method"] == "alipay.trade.query"]) == 1


def test_paid_order_is_not_queried_again(client, gateway):
    order_no = _create(client)["order"]["order_no"]
    gateway.nodes["alipay.trade.query"] = trade_query_node(order_no)
    _get(client, order_no)
    second = _get(client, order_no)
    assert second.json()["payment_confirmed"] == "paid"
    assert len(gateway.calls) == 1


# ---------------------------------------------------------------- 凭订单号找回


def _recover(client, order_no, suffix=None, client_id=OTHER_CLIENT):
    body = {"order_no": order_no}
    if suffix is not None:
        body["trade_suffix"] = suffix
    return client.post(
        "/api/payments/recover",
        json=body,
        headers={"X-Lottery-Client-Id": client_id},
    )


def _pay(client, keys, order_no):
    assert _notify(client, signed_notification(keys, out_trade_no=order_no)).text == "success"


def _trade_suffix(repo, order_no, digits=6):
    return repo.get_payment_order(order_no)["alipay_trade_no"][-digits:]


def _paid(client, keys, client_id=CLIENT):
    order_no = _create(client, client_id)["order"]["order_no"]
    _pay(client, keys, order_no)
    return order_no


def test_recover_moves_unused_credit_to_the_current_browser(client, keys, repo):
    order_no = _paid(client, keys)

    response = _recover(client, order_no, suffix=_trade_suffix(repo, order_no))

    assert response.status_code == 200
    assert response.json()["order"]["status"] == "paid"
    assert response.json()["available_credits"] == 1
    assert response.json()["has_result"] is False
    assert response.json()["order"]["order_no"] == order_no
    assert "alipay_trade_no" not in response.json()["order"]
    assert repo.available_prediction_credits(CLIENT) == 0
    assert repo.available_prediction_credits(OTHER_CLIENT) == 1
    assert repo.get_payment_order(order_no)["client_id"] == OTHER_CLIENT
    assert repo.get_payment_order(order_no)["rebound_at"]


def test_recover_accepts_the_full_trade_no(client, keys, repo):
    order_no = _paid(client, keys)
    trade_no = repo.get_payment_order(order_no)["alipay_trade_no"]

    assert _recover(client, order_no, suffix=trade_no).status_code == 200
    assert repo.get_payment_order(order_no)["client_id"] == OTHER_CLIENT


@pytest.mark.parametrize("suffix", [None, "", "0001", "00001", "abcdef", " 12 34 56"])
def test_recover_requires_at_least_six_trade_digits(client, keys, repo, suffix):
    order_no = _paid(client, keys)
    if suffix == "0001":
        suffix = _trade_suffix(repo, order_no, 4)
    if suffix == "00001":
        suffix = _trade_suffix(repo, order_no, 5)

    response = _recover(client, order_no, suffix=suffix)

    assert response.status_code == 404
    assert response.json() == {"detail": "order not found"}
    assert repo.get_payment_order(order_no)["client_id"] == CLIENT


def test_recover_unknown_pending_and_wrong_suffix_look_the_same(client, keys, repo):
    paid_no = _paid(client, keys)
    pending_no = _create(client)["order"]["order_no"]

    missing = _recover(client, "LL20260101000000abcdefabcd", suffix="000001")
    pending = _recover(client, pending_no, suffix="000001")
    wrong = _recover(client, paid_no, suffix="999999")

    assert missing.status_code == pending.status_code == wrong.status_code == 404
    assert missing.json() == pending.json() == wrong.json() == {"detail": "order not found"}
    assert repo.get_payment_order(paid_no)["client_id"] == CLIENT
    assert repo.get_payment_order(pending_no)["client_id"] == CLIENT


def test_recover_moves_an_order_only_once(client, keys, repo):
    order_no = _paid(client, keys)
    suffix = _trade_suffix(repo, order_no)
    assert _recover(client, order_no, suffix=suffix).status_code == 200

    third = _recover(client, order_no, suffix=suffix, client_id="client-cccccccc-0003")
    back = _recover(client, order_no, suffix=suffix, client_id=CLIENT)

    assert third.status_code == back.status_code == 404
    assert third.json() == {"detail": "order not found"}
    assert repo.get_payment_order(order_no)["client_id"] == OTHER_CLIENT


def test_recover_locks_an_order_after_five_wrong_suffixes(client, keys, repo):
    order_no = _paid(client, keys)
    guesses = [
        _recover(client, order_no, suffix=f"9{index:05d}", client_id=f"client-guess{index:04d}-x")
        for index in range(5)
    ]
    assert [response.status_code for response in guesses] == [404] * 5

    right = _recover(client, order_no, suffix=_trade_suffix(repo, order_no))

    assert right.status_code == 404
    assert right.json() == {"detail": "order not found"}
    assert repo.get_payment_order(order_no)["client_id"] == CLIENT


def test_recover_survives_four_wrong_suffixes(client, keys, repo):
    order_no = _paid(client, keys)
    for index in range(4):
        _recover(client, order_no, suffix=f"9{index:05d}", client_id=f"client-guess{index:04d}-x")

    assert _recover(client, order_no, suffix=_trade_suffix(repo, order_no)).status_code == 200


def test_recover_refunded_order_fails(client, keys, repo):
    order_no = _paid(client, keys)
    _notify(client, signed_notification(keys, out_trade_no=order_no, trade_status="TRADE_CLOSED"))

    assert _recover(client, order_no, suffix=_trade_suffix(repo, order_no)).status_code == 404
    assert repo.get_payment_order(order_no)["client_id"] == CLIENT


def test_recover_logs_the_move_without_full_client_ids(client, keys, repo, caplog):
    order_no = _paid(client, keys)
    with caplog.at_level("INFO", logger="lottery_luck"):
        assert _recover(client, order_no, suffix=_trade_suffix(repo, order_no)).status_code == 200

    lines = [record.getMessage() for record in caplog.records if "rebound" in record.getMessage()]
    assert len(lines) == 1
    assert order_no in lines[0]
    assert CLIENT[:8] in lines[0] and OTHER_CLIENT[:8] in lines[0]
    assert CLIENT not in lines[0] and OTHER_CLIENT not in lines[0]


def test_recover_moves_a_stored_result(client, keys, repo):
    order_no = _paid(client, keys)
    assert repo.claim_prediction_credit(CLIENT) == order_no
    payload = {"game_key": "ssq", "numbers": [1, 2, 3, 4, 5, 6], "special": [7]}
    assert repo.save_prediction_result(order_no, CLIENT, payload)

    response = _recover(client, order_no, suffix=_trade_suffix(repo, order_no))

    assert response.status_code == 200
    assert response.json()["has_result"] is True
    assert response.json()["order"]["status"] == "used"
    assert response.json()["available_credits"] == 0
    fetched = client.get(
        f"/api/payments/orders/{order_no}/result",
        headers={"X-Lottery-Client-Id": OTHER_CLIENT},
    )
    assert fetched.status_code == 200
    assert fetched.json()["prediction"]["numbers"] == [1, 2, 3, 4, 5, 6]
    assert client.get(
        f"/api/payments/orders/{order_no}/result",
        headers={"X-Lottery-Client-Id": CLIENT},
    ).status_code == 404


def test_recover_wrong_orders_are_rate_limited(client):
    statuses = [
        _recover(client, f"LL20260101000000{index:012d}", suffix="000001").status_code
        for index in range(9)
    ]
    assert statuses[:8] == [404] * 8
    assert statuses[8] == 429


# ---------------------------------------------------------------- 异步通知


def test_notify_with_valid_signature_marks_paid(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]

    response = _notify(client, signed_notification(keys, out_trade_no=order_no))

    assert response.status_code == 200
    assert response.text == "success"
    assert response.headers["content-type"].startswith("text/plain")
    assert _status_of(repo, order_no) == ("paid", "2026120822001400000000000001")


def test_duplicate_notify_is_idempotent(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    params = signed_notification(keys, out_trade_no=order_no)

    first = _notify(client, params)
    second = _notify(client, params)

    assert first.text == second.text == "success"
    status = client.get("/api/payments/status", headers={"X-Lottery-Client-Id": CLIENT})
    assert status.json()["available_credits"] == 1


def test_notify_after_order_was_used_does_not_restore_credit(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    params = signed_notification(keys, out_trade_no=order_no)
    _notify(client, params)
    assert repo.claim_prediction_credit(CLIENT) == order_no

    assert _notify(client, params).text == "success"
    assert _status_of(repo, order_no)[0] == "used"


def test_notify_with_forged_signature_is_rejected(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    forged = KeySet(app_key=keys.app_key, alipay_key=generate_key())

    response = _notify(client, signed_notification(forged, out_trade_no=order_no))

    assert response.status_code == 400
    assert response.text == "fail"
    assert _status_of(repo, order_no)[0] == "pending"


def test_notify_with_amount_mismatch_is_rejected(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]

    response = _notify(client, signed_notification(keys, out_trade_no=order_no, total_amount="0.01"))

    assert response.text == "fail"
    assert _status_of(repo, order_no)[0] == "pending"


def test_notify_for_another_app_is_rejected(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    params = signed_notification(keys, out_trade_no=order_no, app_id="2021999999999999")

    response = _notify(client, params)

    assert response.text == "fail"
    assert _status_of(repo, order_no)[0] == "pending"


def test_notify_for_another_seller_is_rejected_when_configured(client, keys, repo, monkeypatch):
    monkeypatch.setenv("ALIPAY_SELLER_ID", TEST_SELLER_ID)
    order_no = _create(client)["order"]["order_no"]
    params = signed_notification(keys, out_trade_no=order_no, seller_id="2088999999999999")

    assert _notify(client, params).text == "fail"
    assert _status_of(repo, order_no)[0] == "pending"


def test_notify_for_unknown_order_is_not_acknowledged(client, keys):
    response = _notify(client, signed_notification(keys, out_trade_no="LLunknown000000000000000000"))
    assert response.text == "fail"


def test_notify_settles_when_the_payment_flag_is_off(client, keys, repo, monkeypatch):
    order_no = _create(client)["order"]["order_no"]
    monkeypatch.setenv("LOTTERY_LUCK_PAYMENT_ENABLED", "false")

    assert _notify(client, signed_notification(keys, out_trade_no=order_no)).text == "success"
    assert _status_of(repo, order_no)[0] == "paid"
    assert client.post("/api/payments/orders", headers={"X-Lottery-Client-Id": CLIENT}).status_code == 404


def test_trade_closed_refunds_a_paid_order(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    _pay(client, keys, order_no)

    response = _notify(client, signed_notification(keys, out_trade_no=order_no, trade_status="TRADE_CLOSED"))

    assert response.text == "success"
    assert repo.available_prediction_credits(CLIENT) == 0
    assert repo.claim_prediction_credit(CLIENT) is None
    body = _get(client, order_no).json()
    assert body["order"]["status"] == "refunded"
    assert body["payment_confirmed"] == "refunded"


def test_trade_closed_does_not_restore_a_used_order(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    _pay(client, keys, order_no)
    assert repo.claim_prediction_credit(CLIENT) == order_no

    assert _notify(client, signed_notification(keys, out_trade_no=order_no, trade_status="TRADE_CLOSED")).text == "success"

    assert repo.release_prediction_credit(order_no) is False
    assert _status_of(repo, order_no)[0] == "used"
    assert repo.get_payment_order(order_no)["refunded_at"]


def _refund_closed(keys, order_no, **fields):
    return signed_notification(
        keys,
        out_trade_no=order_no,
        trade_status="TRADE_CLOSED",
        gmt_payment="2026-12-08 12:00:00",
        gmt_refund="2026-12-08 12:05:00",
        refund_fee="1.00",
        **fields,
    )


def test_refund_close_before_the_success_notice_keeps_the_order_unpaid(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]

    assert _notify(client, _refund_closed(keys, order_no)).text == "success"
    assert repo.get_payment_order(order_no)["refunded_at"]
    retried = _notify(client, signed_notification(keys, out_trade_no=order_no))

    assert retried.text == "success"
    assert _status_of(repo, order_no)[0] == "pending"
    assert repo.available_prediction_credits(CLIENT) == 0
    assert _get(client, order_no).json()["order"]["status"] == "refunded"


def test_timeout_close_without_payment_trace_still_settles_a_late_payment(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    closed = signed_notification(keys, out_trade_no=order_no, trade_status="TRADE_CLOSED")

    assert _notify(client, closed).text == "success"
    assert repo.get_payment_order(order_no)["closed_at"]
    assert not repo.get_payment_order(order_no)["refunded_at"]
    assert _notify(client, signed_notification(keys, out_trade_no=order_no)).text == "success"

    assert _status_of(repo, order_no)[0] == "paid"
    assert repo.available_prediction_credits(CLIENT) == 1


def test_local_timeout_close_then_late_payment_still_settles(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    assert repo.mark_payment_order_closed(order_no)

    assert _notify(client, signed_notification(keys, out_trade_no=order_no)).text == "success"
    assert _status_of(repo, order_no)[0] == "paid"


def test_success_then_refund_close_marks_the_order_refunded(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    _pay(client, keys, order_no)

    assert _notify(client, _refund_closed(keys, order_no)).text == "success"
    assert _notify(client, signed_notification(keys, out_trade_no=order_no)).text == "success"

    assert repo.get_payment_order(order_no)["refunded_at"]
    assert repo.available_prediction_credits(CLIENT) == 0


def test_close_for_another_trade_no_does_not_refund(client, keys, repo, caplog):
    order_no = _create(client)["order"]["order_no"]
    _pay(client, keys, order_no)
    other = _refund_closed(keys, order_no, trade_no="2026120822001400000000009999")

    with caplog.at_level("WARNING", logger="lottery_luck"):
        assert _notify(client, other).text == "success"

    assert not repo.get_payment_order(order_no)["refunded_at"]
    assert repo.available_prediction_credits(CLIENT) == 1
    assert any("trade_no" in record.getMessage() for record in caplog.records)


def test_reconcile_settles_a_paid_order_when_notify_never_arrived(client, gateway, repo, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "cron-test-secret")
    order_no = _create(client)["order"]["order_no"]
    _age_order(repo, order_no, "2026-12-08T00:00:00+00:00")
    gateway.nodes["alipay.trade.query"] = trade_query_node(order_no)

    denied = client.get("/api/cron/reconcile-payments")
    response = client.get(
        "/api/cron/reconcile-payments",
        headers={"Authorization": "Bearer cron-test-secret"},
    )

    assert denied.status_code == 401
    assert response.status_code == 200
    assert response.json()["settled"] == 1
    assert _status_of(repo, order_no) == ("paid", "2026120822001400000000000002")


def _save_result_at(repo, order_no, created_at):
    assert repo.save_prediction_result(order_no, CLIENT, {"numbers": [1]})
    with sqlite3.connect(repo.db_path) as connection:
        connection.execute(
            "UPDATE prediction_results SET created_at = ? WHERE order_no = ?",
            (created_at, order_no),
        )


def _cron(client):
    return client.get(
        "/api/cron/reconcile-payments",
        headers={"Authorization": "Bearer cron-test-secret"},
    )


def test_reconcile_prunes_results_older_than_thirty_days(client, repo, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "cron-test-secret")
    old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat(timespec="seconds")
    recent = (datetime.now(timezone.utc) - timedelta(days=29)).isoformat(timespec="seconds")
    _save_result_at(repo, "LL20261101000000aaaaaaaaaaaa", old)
    _save_result_at(repo, "LL20261110000000bbbbbbbbbbbb", recent)

    response = _cron(client)

    assert response.json()["ok"] is True
    assert response.json()["pruned_results"] == 1
    assert repo.get_prediction_result("LL20261101000000aaaaaaaaaaaa") is None
    assert repo.get_prediction_result("LL20261110000000bbbbbbbbbbbb") is not None


def test_reconcile_prunes_results_even_without_payment_configuration(client, repo, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "cron-test-secret")
    monkeypatch.delenv("ALIPAY_PRIVATE_KEY", raising=False)
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(timespec="seconds")
    _save_result_at(repo, "LL20261101000000cccccccccccc", old)

    response = _cron(client)

    assert response.json()["ok"] is False
    assert response.json()["pruned_results"] == 1
    assert repo.get_prediction_result("LL20261101000000cccccccccccc") is None


def test_reconcile_closes_an_unpaid_order_after_it_expires(client, gateway, repo, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "cron-test-secret")
    order_no = _create(client)["order"]["order_no"]
    _age_order(repo, order_no, "2026-12-08T00:00:00+00:00")
    gateway.nodes["alipay.trade.query"] = trade_not_exist_node(order_no)

    response = client.get(
        "/api/cron/reconcile-payments",
        headers={"Authorization": "Bearer cron-test-secret"},
    )

    assert response.json()["closed"] == 1
    body = _get(client, order_no).json()
    assert body["order"]["status"] == "closed"
    assert body["payment_confirmed"] == "unpaid"
    assert repo.available_prediction_credits(CLIENT) == 0


def test_admin_lists_orders_and_settles_only_when_alipay_confirms(client, gateway, repo, monkeypatch):
    monkeypatch.setenv("LOTTERY_LUCK_ADMIN_TOKEN", "admin-test-token")
    headers = {"X-Lottery-Admin-Token": "admin-test-token"}
    order_no = _create(client)["order"]["order_no"]

    assert client.get("/api/admin/payments/orders").status_code == 401
    listed = client.get("/api/admin/payments/orders", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["orders"][0]["order_no"] == order_no
    assert listed.json()["orders"][0]["status"] == "pending"
    assert listed.json()["orders"][0]["amount_cents"] == 100

    gateway.nodes["alipay.trade.query"] = trade_not_exist_node(order_no)
    unpaid = client.post(f"/api/admin/payments/orders/{order_no}/settle", headers=headers)
    assert unpaid.status_code == 409
    assert _status_of(repo, order_no)[0] == "pending"

    gateway.nodes["alipay.trade.query"] = trade_query_node(order_no)
    settled = client.post(f"/api/admin/payments/orders/{order_no}/settle", headers=headers)
    assert settled.status_code == 200
    assert settled.json()["order"]["status"] == "paid"
    assert settled.json()["order"]["alipay_trade_no"]


def _age_order(repo, order_no, created_at):
    with sqlite3.connect(repo.db_path) as connection:
        connection.execute(
            "UPDATE payment_orders SET created_at = ? WHERE order_no = ?",
            (created_at, order_no),
        )


def test_notify_waiting_status_is_acknowledged_without_settling(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    params = signed_notification(keys, out_trade_no=order_no, trade_status="WAIT_BUYER_PAY")
    assert _notify(client, params).text == "success"
    assert _status_of(repo, order_no)[0] == "pending"


def test_notify_with_duplicate_fields_is_rejected(client, keys):
    order_no = _create(client)["order"]["order_no"]
    body = urlencode(signed_notification(keys, out_trade_no=order_no)) + "&total_amount=1.00"
    response = client.post(
        NOTIFY_PATH,
        content=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.text == "fail"


def test_notify_with_different_trade_no_for_paid_order_keeps_first(client, keys, repo):
    order_no = _create(client)["order"]["order_no"]
    _notify(client, signed_notification(keys, out_trade_no=order_no))
    second = signed_notification(keys, out_trade_no=order_no, trade_no="2026120822001400000000009999")

    assert _notify(client, second).text == "success"
    assert _status_of(repo, order_no) == ("paid", "2026120822001400000000000001")
