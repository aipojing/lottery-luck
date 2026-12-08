"""支付宝 AI 网页应用收款协议层：签名串、验签、支付链接、查单与异步通知。"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from alipay_fakes import (
    TEST_APP_ID,
    TEST_SELLER_ID,
    FakeAlipayGateway,
    KeySet,
    bare_base64,
    generate_key,
    private_pem,
    public_pem,
    query_params_of,
    sign,
    signed_notification,
    trade_not_exist_node,
    trade_query_node,
    verify,
)

from lottery_luck import alipay
from lottery_luck.alipay import (
    AlipayConfigError,
    AlipayGatewayError,
    AlipayTradeNotFound,
    AlipayVerificationError,
)

NOW = datetime(2026, 12, 8, 4, 30, 0, tzinfo=timezone.utc)
ORDER_NO = "LL20261208123000abcdef012345"


@pytest.fixture(scope="module")
def keys() -> KeySet:
    return KeySet(app_key=generate_key(), alipay_key=generate_key())


@pytest.fixture()
def config(keys):
    return alipay.load_alipay_config(keys.env())


# ---------------------------------------------------------------- 金额


@pytest.mark.parametrize(
    ("cents", "text"),
    [(100, "1.00"), (1, "0.01"), (1990, "19.90"), (0, "0.00"), (123456, "1234.56")],
)
def test_yuan_from_cents_is_exact(cents, text):
    assert alipay.yuan_from_cents(cents) == text


def test_yuan_from_cents_rejects_negative_and_non_int():
    with pytest.raises(ValueError):
        alipay.yuan_from_cents(-1)
    with pytest.raises(TypeError):
        alipay.yuan_from_cents(1.0)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "cents"),
    [("1.00", 100), ("1", 100), ("1.5", 150), ("0.01", 1), ("19.90", 1990)],
)
def test_cents_from_yuan_reads_two_decimals(text, cents):
    assert alipay.cents_from_yuan(text) == cents


@pytest.mark.parametrize("text", ["", "-1", "1.001", "1e2", ".5", "1.", "abc", "1,00", " "])
def test_cents_from_yuan_refuses_what_it_cannot_read_exactly(text):
    assert alipay.cents_from_yuan(text) is None


# ---------------------------------------------------------------- 签名串与原始子串


def test_sign_content_sorts_and_skips_empty_and_sign():
    params = {"method": "x", "app_id": "1", "sign": "zzz", "empty": "", "charset": "utf-8"}
    assert alipay.sign_content(params) == "app_id=1&charset=utf-8&method=x"


def test_raw_object_extracts_exact_signed_bytes():
    body = '{"alipay_x_response":{"a":"}{\\"","b":{"c":1}},"sign":"S"}'
    assert alipay.raw_object(body, "alipay_x_response") == '{"a":"}{\\"","b":{"c":1}}'
    assert alipay.raw_object(body, "missing") is None


def test_raw_object_returns_none_for_unterminated_object():
    assert alipay.raw_object('{"k":{"a":1', "k") is None


def test_rsa2_round_trip_and_tamper_detection(keys):
    signature = alipay.rsa2_sign(keys.app_key, "a=1&b=2")
    assert verify(keys.app_key, "a=1&b=2", signature)
    public = keys.app_key.public_key()
    assert alipay.rsa2_verify(public, "a=1&b=2", signature)
    assert not alipay.rsa2_verify(public, "a=1&b=3", signature)
    assert not alipay.rsa2_verify(public, "a=1&b=2", "not-base64!")
    assert not alipay.rsa2_verify(public, "a=1&b=2", "")


# ---------------------------------------------------------------- 配置


def test_config_accepts_pem_bare_base64_and_escaped_newlines(keys):
    pem_config = alipay.load_alipay_config(keys.env())
    bare_config = alipay.load_alipay_config(
        keys.env(
            ALIPAY_PRIVATE_KEY=bare_base64(private_pem(keys.app_key)),
            ALIPAY_PUBLIC_KEY=bare_base64(public_pem(keys.alipay_key)),
        )
    )
    escaped_config = alipay.load_alipay_config(
        keys.env(ALIPAY_PRIVATE_KEY=private_pem(keys.app_key).replace("\n", "\\n"))
    )
    for loaded in (pem_config, bare_config, escaped_config):
        assert loaded.app_id == TEST_APP_ID
        assert loaded.gateway_url == alipay.DEFAULT_GATEWAY_URL
        assert loaded.seller_id is None


def test_config_accepts_pkcs1_private_key(keys):
    from cryptography.hazmat.primitives import serialization

    pkcs1 = keys.app_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode("ascii")
    assert alipay.load_alipay_config(keys.env(ALIPAY_PRIVATE_KEY=bare_base64(pkcs1)))


@pytest.mark.parametrize("missing", ["ALIPAY_APP_ID", "ALIPAY_PRIVATE_KEY", "ALIPAY_PUBLIC_KEY"])
def test_config_names_the_missing_variable(keys, missing):
    env = {k: v for k, v in keys.env().items() if k != missing}
    with pytest.raises(AlipayConfigError, match=missing):
        alipay.load_alipay_config(env)


def test_config_error_never_echoes_key_material(keys):
    secret = "MIIBroken" + "x" * 64
    with pytest.raises(AlipayConfigError) as excinfo:
        alipay.load_alipay_config(keys.env(ALIPAY_PRIVATE_KEY=secret))
    assert "ALIPAY_PRIVATE_KEY" in str(excinfo.value)
    assert secret not in str(excinfo.value)
    with pytest.raises(AlipayConfigError, match="ALIPAY_PUBLIC_KEY"):
        alipay.load_alipay_config(keys.env(ALIPAY_PUBLIC_KEY="not-a-key"))


def test_config_rejects_non_https_gateway_and_bad_seller_id(keys):
    with pytest.raises(AlipayConfigError, match="ALIPAY_GATEWAY_URL"):
        alipay.load_alipay_config(keys.env(ALIPAY_GATEWAY_URL="http://example.com/gateway.do"))
    with pytest.raises(AlipayConfigError, match="ALIPAY_SELLER_ID"):
        alipay.load_alipay_config(keys.env(ALIPAY_SELLER_ID="12345"))
    loaded = alipay.load_alipay_config(
        keys.env(
            ALIPAY_SELLER_ID=TEST_SELLER_ID,
            ALIPAY_GATEWAY_URL="https://openapi-sandbox.dl.alipaydev.com/gateway.do",
        )
    )
    assert loaded.seller_id == TEST_SELLER_ID
    assert loaded.gateway_url.startswith("https://openapi-sandbox")


def test_config_repr_hides_keys(config):
    assert "PRIVATE" not in repr(config)
    assert "RSAPrivateKey" not in repr(config)


# ---------------------------------------------------------------- 支付链接


def test_page_pay_url_is_signed_page_pay_with_fast_instant_product(config, keys):
    url = alipay.build_page_pay_url(
        config,
        order_no=ORDER_NO,
        amount_cents=100,
        subject="数运合参 · 单次起盘",
        notify_url="https://api.example.com/api/payments/alipay/notify",
        return_url="https://cp.example.com/?payment_order=" + ORDER_NO,
        now=NOW,
        expires_at=datetime(2026, 12, 8, 5, 0, 0, tzinfo=timezone.utc),
    )

    assert url.startswith(alipay.DEFAULT_GATEWAY_URL + "?")
    params = query_params_of(url)
    assert params["method"] == "alipay.trade.page.pay"
    assert params["app_id"] == TEST_APP_ID
    assert params["sign_type"] == "RSA2"
    assert params["charset"] == "utf-8"
    assert params["version"] == "1.0"
    assert params["format"] == "JSON"
    assert params["timestamp"] == "2026-12-08 12:30:00"  # 北京时间
    assert params["notify_url"] == "https://api.example.com/api/payments/alipay/notify"
    assert params["return_url"].endswith("payment_order=" + ORDER_NO)
    biz = json.loads(params["biz_content"])
    assert biz == {
        "out_trade_no": ORDER_NO,
        "total_amount": "1.00",
        "subject": "数运合参 · 单次起盘",
        "product_code": "FAST_INSTANT_TRADE_PAY",
        "time_expire": "2026-12-08 13:00:00",
    }
    assert verify(keys.app_key, alipay.sign_content(params), params["sign"])


def test_page_pay_url_refuses_bad_amount_or_order_no(config):
    common = {
        "subject": "s",
        "notify_url": "https://a/n",
        "return_url": "https://a/r",
        "now": NOW,
        "expires_at": NOW,
    }
    with pytest.raises(ValueError):
        alipay.build_page_pay_url(config, order_no=ORDER_NO, amount_cents=0, **common)
    with pytest.raises(ValueError):
        alipay.build_page_pay_url(config, order_no="bad no!", amount_cents=100, **common)


# ---------------------------------------------------------------- 查单


def test_query_trade_reads_verified_paid_trade(config, keys):
    gateway = FakeAlipayGateway(keys, nodes={"alipay.trade.query": trade_query_node(ORDER_NO)})

    record = alipay.query_trade(config, gateway, ORDER_NO, now=NOW)

    assert record.out_trade_no == ORDER_NO
    assert record.trade_status == "TRADE_SUCCESS"
    assert record.total_amount_cents == 100
    assert record.trade_no == "2026120822001400000000000002"
    assert record.is_paid
    assert gateway.biz_content() == {"out_trade_no": ORDER_NO}
    assert gateway.calls[0]["method"] == "alipay.trade.query"
    assert "notify_url" not in gateway.calls[0]


def test_query_trade_finished_counts_as_paid_and_wait_does_not(config, keys):
    finished = FakeAlipayGateway(
        keys, nodes={"alipay.trade.query": trade_query_node(ORDER_NO, trade_status="TRADE_FINISHED")}
    )
    waiting = FakeAlipayGateway(
        keys, nodes={"alipay.trade.query": trade_query_node(ORDER_NO, trade_status="WAIT_BUYER_PAY")}
    )
    assert alipay.query_trade(config, finished, ORDER_NO, now=NOW).is_paid
    assert not alipay.query_trade(config, waiting, ORDER_NO, now=NOW).is_paid


def test_query_trade_not_exist_is_its_own_error(config, keys):
    gateway = FakeAlipayGateway(keys, nodes={"alipay.trade.query": trade_not_exist_node(ORDER_NO)})
    with pytest.raises(AlipayTradeNotFound):
        alipay.query_trade(config, gateway, ORDER_NO, now=NOW)


def test_query_trade_rejects_forged_response_signature(config, keys):
    gateway = FakeAlipayGateway(keys)
    forged_key = generate_key()
    node = json.dumps(trade_query_node(ORDER_NO), separators=(",", ":"))
    gateway.raw_bodies["alipay.trade.query"] = (
        f'{{"alipay_trade_query_response":{node},"sign":"{sign(forged_key, node)}"}}'
    )
    with pytest.raises(AlipayGatewayError, match="signature"):
        alipay.query_trade(config, gateway, ORDER_NO, now=NOW)


def test_query_trade_verifies_raw_substring_not_reserialized_json(config, keys):
    gateway = FakeAlipayGateway(keys)
    # 支付宝原样输出的 JSON 带空格和非 ASCII：必须对原文验签，而不是重新序列化后的串。
    raw = '{"code": "10000", "msg": "Success", "out_trade_no": "%s", "trade_no": "T1",' \
          ' "trade_status": "TRADE_SUCCESS", "total_amount": "1.00", "buyer": "张三"}' % ORDER_NO
    gateway.raw_bodies["alipay.trade.query"] = (
        '{"alipay_trade_query_response": %s, "sign": "%s"}' % (raw, sign(keys.alipay_key, raw))
    )
    assert alipay.query_trade(config, gateway, ORDER_NO, now=NOW).is_paid


def test_query_trade_rejects_response_about_another_order_or_app(config, keys):
    other_order = FakeAlipayGateway(
        keys, nodes={"alipay.trade.query": trade_query_node("LLother0000000000000000000")}
    )
    other_app = FakeAlipayGateway(
        keys, nodes={"alipay.trade.query": trade_query_node(ORDER_NO, app_id="2021999999999999")}
    )
    for gateway in (other_order, other_app):
        with pytest.raises(AlipayGatewayError):
            alipay.query_trade(config, gateway, ORDER_NO, now=NOW)


def test_query_trade_http_error_and_business_error_are_gateway_errors(config, keys):
    http_error = FakeAlipayGateway(
        keys, nodes={"alipay.trade.query": trade_query_node(ORDER_NO)}, status_code=502
    )
    with pytest.raises(AlipayGatewayError, match="HTTP 502"):
        alipay.query_trade(config, http_error, ORDER_NO, now=NOW)

    permissions = FakeAlipayGateway(
        keys,
        nodes={
            "alipay.trade.query": {
                "code": "40006",
                "msg": "Insufficient Permissions",
                "sub_code": "isv.insufficient-isv-permissions",
                "sub_msg": "ISV权限不足",
            }
        },
    )
    with pytest.raises(AlipayGatewayError) as excinfo:
        alipay.query_trade(config, permissions, ORDER_NO, now=NOW)
    assert excinfo.value.sub_code == "isv.insufficient-isv-permissions"
    assert not isinstance(excinfo.value, AlipayTradeNotFound)


def test_query_trade_signed_error_response_is_gateway_error(config, keys):
    gateway = FakeAlipayGateway(keys)
    gateway.raw_bodies["alipay.trade.query"] = gateway.signed_body(
        "alipay.trade.query",
        {"code": "40002", "msg": "Invalid Arguments", "sub_code": "isv.invalid-app-id"},
        error=True,
    )
    with pytest.raises(AlipayGatewayError):
        alipay.query_trade(config, gateway, ORDER_NO, now=NOW)


def test_query_trade_undecodable_body_is_gateway_error(config, keys):
    gateway = FakeAlipayGateway(keys)
    gateway.raw_bodies["alipay.trade.query"] = "<html>bad gateway</html>"
    with pytest.raises(AlipayGatewayError):
        alipay.query_trade(config, gateway, ORDER_NO, now=NOW)


def test_query_trade_in_foreign_currency_is_not_paid(config, keys):
    gateway = FakeAlipayGateway(
        keys, nodes={"alipay.trade.query": trade_query_node(ORDER_NO, trans_currency="USD")}
    )
    assert not alipay.query_trade(config, gateway, ORDER_NO, now=NOW).is_paid


# ---------------------------------------------------------------- 异步通知


def test_notification_with_valid_signature_is_parsed(config, keys):
    params = signed_notification(keys, out_trade_no=ORDER_NO)

    notice = alipay.verify_notification(config, params)

    assert notice.out_trade_no == ORDER_NO
    assert notice.trade_no == "2026120822001400000000000001"
    assert notice.total_amount_cents == 100
    assert notice.is_paid


def test_notification_signature_excludes_sign_type(config, keys):
    params = signed_notification(keys, out_trade_no=ORDER_NO)
    # sign_type 不参与通知签名：改它不应影响验签。
    assert alipay.verify_notification(config, {**params, "sign_type": "RSA"}).is_paid


@pytest.mark.parametrize(
    "tamper",
    [
        {"total_amount": "0.01"},
        {"out_trade_no": "LLother0000000000000000000"},
        {"sign": ""},
    ],
)
def test_notification_rejects_tampered_or_unsigned(config, keys, tamper):
    params = {**signed_notification(keys, out_trade_no=ORDER_NO), **tamper}
    with pytest.raises(AlipayVerificationError):
        alipay.verify_notification(config, params)


def test_notification_signed_by_another_key_is_rejected(config, keys):
    forged = KeySet(app_key=keys.app_key, alipay_key=generate_key())
    with pytest.raises(AlipayVerificationError):
        alipay.verify_notification(config, signed_notification(forged, out_trade_no=ORDER_NO))


def test_notification_for_another_app_is_rejected(config, keys):
    params = signed_notification(keys, out_trade_no=ORDER_NO, app_id="2021999999999999")
    with pytest.raises(AlipayVerificationError, match="app_id"):
        alipay.verify_notification(config, params)


def test_notification_for_another_seller_is_rejected_when_seller_configured(keys):
    configured = alipay.load_alipay_config(keys.env(ALIPAY_SELLER_ID=TEST_SELLER_ID))
    params = signed_notification(keys, out_trade_no=ORDER_NO, seller_id="2088999999999999")
    with pytest.raises(AlipayVerificationError, match="seller_id"):
        alipay.verify_notification(configured, params)
    assert alipay.verify_notification(
        configured, signed_notification(keys, out_trade_no=ORDER_NO)
    ).is_paid


def test_notification_in_foreign_currency_is_rejected(config, keys):
    params = signed_notification(keys, out_trade_no=ORDER_NO, trans_currency="USD")
    with pytest.raises(AlipayVerificationError):
        alipay.verify_notification(config, params)


def test_paid_notification_without_amount_or_trade_no_is_rejected(config, keys):
    for missing in ("total_amount", "trade_no"):
        params = signed_notification(keys, out_trade_no=ORDER_NO, **{missing: ""})
        with pytest.raises(AlipayVerificationError):
            alipay.verify_notification(config, params)


def test_waiting_notification_is_not_paid(config, keys):
    params = signed_notification(keys, out_trade_no=ORDER_NO, trade_status="WAIT_BUYER_PAY")
    assert not alipay.verify_notification(config, params).is_paid


def test_httpx_transport_declares_utf8_form_charset(monkeypatch):
    """真实网关按请求头的 charset 决定应答编码与签名字节；缺省时按 GBK 应答，验签必然失败。"""
    import httpx

    from lottery_luck import alipay

    captured = {}

    def fake_post(url, **kwargs):
        captured.update(kwargs)
        return httpx.Response(200, text="{}", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)

    alipay.HttpxGatewayTransport().post_form("https://gateway.invalid/gateway.do", {"a": "中"})

    assert captured["headers"]["Content-Type"] == "application/x-www-form-urlencoded;charset=utf-8"
    assert captured["data"] == {"a": "中"}
