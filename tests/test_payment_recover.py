"""凭订单号找回：交易号尾号必填、每单只转一次、猜错次数上限、日志不打全 client id。"""

from __future__ import annotations

import pytest
from alipay_fakes import signed_notification

from test_payment_routes import (  # noqa: F401  （夹具按名字注入）
    CLIENT,
    OTHER_CLIENT,
    _create,
    _notify,
    _pay,
    client,
    gateway,
    keys,
    payment_env,
    repo,
)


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
