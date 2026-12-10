"""支付宝「AI 网页应用收款」协议层（公钥方式 RSA2）。

照搬 aipojing `services/api-rs/crates/payment/src/channels/alipay/{sign,gateway,pay}.rs`：

* 签名串：参数按键排序，去掉 `sign` 与空值，`key=value` 用 `&` 连接；异步通知另外去掉 `sign_type`。
* 下单：`alipay.trade.page.pay`，PC 与手机网页都传 `product_code=FAST_INSTANT_TRADE_PAY`，
  只在本地签名出跳转链接，不向网关发请求。
* 查单：`alipay.trade.query`，验签对象是响应体里 `alipay_trade_query_response` 那段原始 JSON
  子串（`raw_object`），而不是重新序列化后的结果；`ACQ.TRADE_NOT_EXIST` 单独成异常，不能入账。
* 金额全程整数分，与支付宝的两位小数元字符串互转时不经过浮点。

本模块只做协议，不碰数据库；是否入账由 `payments.py` 判断。
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, NamedTuple, Protocol
from urllib.parse import urlencode

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

DEFAULT_GATEWAY_URL = "https://openapi.alipay.com/gateway.do"
PAGE_PAY_METHOD = "alipay.trade.page.pay"
TRADE_QUERY_METHOD = "alipay.trade.query"
PAGE_PAY_PRODUCT_CODE = "FAST_INSTANT_TRADE_PAY"
PAID_TRADE_STATUSES = frozenset({"TRADE_SUCCESS", "TRADE_FINISHED"})
TRADE_NOT_EXIST = "ACQ.TRADE_NOT_EXIST"
SUCCESS_CODE = "10000"
DOMESTIC_CURRENCY = "CNY"
GATEWAY_TIMEOUT_SECONDS = 10.0
# 支付宝按请求头的 charset 决定应答编码和签名所覆盖的字节；不声明时按 GBK 应答，UTF-8 验签必然失败。
FORM_CONTENT_TYPE = "application/x-www-form-urlencoded;charset=utf-8"
BEIJING = timezone(timedelta(hours=8))
BEIJING_FORMAT = "%Y-%m-%d %H:%M:%S"
ORDER_NO_PATTERN = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
SELLER_ID_PATTERN = re.compile(r"^\d{16}$")
_YUAN_PATTERN = re.compile(r"^(\d{1,12})(?:\.(\d{1,2}))?$")

ENV_APP_ID = "ALIPAY_APP_ID"
ENV_PRIVATE_KEY = "ALIPAY_PRIVATE_KEY"
ENV_PUBLIC_KEY = "ALIPAY_PUBLIC_KEY"
ENV_GATEWAY_URL = "ALIPAY_GATEWAY_URL"
ENV_SELLER_ID = "ALIPAY_SELLER_ID"


class AlipayError(Exception):
    """支付宝协议层错误的基类。消息只描述原因，不含密钥或签名原文。"""


class AlipayConfigError(AlipayError):
    """配置缺失或格式不对；消息只点名环境变量。"""


class AlipayGatewayError(AlipayError):
    """网关不可用、响应无法解析、验签失败或业务拒绝：结果未知，不能入账。"""

    def __init__(self, message: str, sub_code: str = "") -> None:
        super().__init__(message)
        self.sub_code = sub_code


class AlipayTradeNotFound(AlipayGatewayError):
    """查单返回 `ACQ.TRADE_NOT_EXIST`：买家还没打开收银台付款，什么都没付。"""


class AlipayVerificationError(AlipayError):
    """异步通知验签或字段校验失败。"""


@dataclass(frozen=True)
class AlipayConfig:
    app_id: str
    private_key: rsa.RSAPrivateKey = field(repr=False)
    alipay_public_key: rsa.RSAPublicKey = field(repr=False)
    gateway_url: str = DEFAULT_GATEWAY_URL
    seller_id: str | None = None


class GatewayResponse(NamedTuple):
    status_code: int
    text: str


class GatewayTransport(Protocol):
    def post_form(self, url: str, params: Mapping[str, str]) -> GatewayResponse: ...


class HttpxGatewayTransport:
    """真实网关传输。测试一律注入假网关，不会走到这里。"""

    def __init__(self, timeout: float = GATEWAY_TIMEOUT_SECONDS) -> None:
        self._timeout = timeout

    def post_form(self, url: str, params: Mapping[str, str]) -> GatewayResponse:
        try:
            response = httpx.post(
                url,
                data=dict(params),
                headers={"Content-Type": FORM_CONTENT_TYPE},
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise AlipayGatewayError(f"gateway transport failed: {type(exc).__name__}") from exc
        return GatewayResponse(response.status_code, response.text)


@dataclass(frozen=True)
class TradeRecord:
    """经过验签的一笔交易状态，来自查单或异步通知。"""

    out_trade_no: str
    trade_no: str
    trade_status: str
    total_amount_cents: int | None
    currency_ok: bool = True
    # 只有异步通知会带：付款时间、退款时间、累计退款金额。用来判断关闭前是否付过款。
    gmt_payment: str = ""
    gmt_refund: str = ""
    refund_fee: str = ""

    @property
    def shows_payment(self) -> bool:
        """TRADE_CLOSED 是否说明“付过款后全额退款”，而不是没付款就超时关闭。"""
        refunded = self.refund_fee not in ("", "0", "0.0", "0.00")
        return bool(self.gmt_payment or self.gmt_refund or refunded)

    @property
    def is_paid(self) -> bool:
        return (
            self.trade_status in PAID_TRADE_STATUSES
            and self.currency_ok
            and bool(self.trade_no)
            and self.total_amount_cents is not None
        )


# ---------------------------------------------------------------- 金额


def yuan_from_cents(cents: int) -> str:
    """整数分 → 支付宝要求的两位小数元字符串，例如 100 → "1.00"。"""
    if isinstance(cents, bool) or not isinstance(cents, int):
        raise TypeError("amount must be integer cents")
    if cents < 0:
        raise ValueError("amount must not be negative")
    return f"{cents // 100}.{cents % 100:02d}"


def cents_from_yuan(text: str) -> int | None:
    """支付宝的元字符串 → 整数分；读不准（负数、三位小数、指数）就返回 None，不做舍入。"""
    match = _YUAN_PATTERN.fullmatch(str(text or ""))
    if match is None:
        return None
    whole, fraction = match.group(1), (match.group(2) or "")
    return int(whole) * 100 + int(fraction.ljust(2, "0"))


# ---------------------------------------------------------------- 签名


def sign_content(params: Mapping[str, str]) -> str:
    """支付宝签名串：按键排序，去掉 `sign` 与空值。"""
    return "&".join(
        f"{key}={value}"
        for key, value in sorted(params.items())
        if key != "sign" and value != ""
    )


def raw_object(body: str, key: str) -> str | None:
    """响应体中 `"key": { ... }` 的原始 JSON 文本（支付宝对这段精确字节签名）。"""
    marker = f'"{key}"'
    start = body.find(marker)
    if start < 0:
        return None
    opening = body.find("{", start + len(marker))
    if opening < 0:
        return None
    return _balanced_object(body, opening)


def _balanced_object(body: str, opening: int) -> str | None:
    depth, in_string, escaped = 0, False, False
    for offset in range(opening, len(body)):
        char = body[offset]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return body[opening : offset + 1]
    return None


def rsa2_sign(private_key: rsa.RSAPrivateKey, content: str) -> str:
    signature = private_key.sign(content.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
    return base64.b64encode(signature).decode("ascii")


def rsa2_verify(public_key: rsa.RSAPublicKey, content: str, signature: str) -> bool:
    try:
        raw_signature = base64.b64decode(signature or "", validate=True)
    except (binascii.Error, ValueError):
        return False
    if not raw_signature:
        return False
    try:
        public_key.verify(raw_signature, content.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        return False
    return True


# ---------------------------------------------------------------- 配置


def load_alipay_config(environ: Mapping[str, str]) -> AlipayConfig:
    """从环境变量读取并校验配置。错误消息只点名变量，绝不带出取值。"""
    app_id = _required(environ, ENV_APP_ID)
    private_key = _load_private_key(_required(environ, ENV_PRIVATE_KEY))
    public_key = _load_public_key(_required(environ, ENV_PUBLIC_KEY))
    gateway_url = (environ.get(ENV_GATEWAY_URL) or "").strip() or DEFAULT_GATEWAY_URL
    if not gateway_url.startswith("https://"):
        raise AlipayConfigError(f"{ENV_GATEWAY_URL} must be an https:// address")
    seller_id = (environ.get(ENV_SELLER_ID) or "").strip() or None
    if seller_id is not None and not SELLER_ID_PATTERN.fullmatch(seller_id):
        raise AlipayConfigError(f"{ENV_SELLER_ID} must be a 16-digit seller ID")
    return AlipayConfig(app_id, private_key, public_key, gateway_url, seller_id)


def _required(environ: Mapping[str, str], name: str) -> str:
    value = (environ.get(name) or "").strip()
    if not value:
        raise AlipayConfigError(f"{name} is required when payment is enabled")
    return value


def _der_from_text(text: str) -> bytes:
    """接受 PEM、无头尾的 Base64，以及把换行写成字面 `\\n` 的单行环境变量。"""
    normalized = text.replace("\\n", "\n")
    body = "".join(
        line.strip() for line in normalized.splitlines() if not line.strip().startswith("-----")
    )
    return base64.b64decode(body, validate=True)


def _load_private_key(text: str) -> rsa.RSAPrivateKey:
    try:
        der = _der_from_text(text)
        key = _private_key_from_der(der)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise AlipayConfigError(f"{ENV_PRIVATE_KEY} is not an RSA private key") from exc
    if not isinstance(key, rsa.RSAPrivateKey):
        raise AlipayConfigError(f"{ENV_PRIVATE_KEY} is not an RSA private key")
    return key


def _private_key_from_der(der: bytes) -> Any:
    try:
        return serialization.load_der_private_key(der, password=None)
    except ValueError:
        # PKCS#1（RSA PRIVATE KEY）：包一层 PEM 头交给 cryptography 识别。
        pem = _pem_wrap(der, "RSA PRIVATE KEY")
        return serialization.load_pem_private_key(pem, password=None)


def _load_public_key(text: str) -> rsa.RSAPublicKey:
    try:
        der = _der_from_text(text)
        key = _public_key_from_der(der)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise AlipayConfigError(f"{ENV_PUBLIC_KEY} is not an RSA public key") from exc
    if not isinstance(key, rsa.RSAPublicKey):
        raise AlipayConfigError(f"{ENV_PUBLIC_KEY} is not an RSA public key")
    return key


def _public_key_from_der(der: bytes) -> Any:
    try:
        return serialization.load_der_public_key(der)
    except ValueError:
        return serialization.load_pem_public_key(_pem_wrap(der, "RSA PUBLIC KEY"))


def _pem_wrap(der: bytes, label: str) -> bytes:
    encoded = base64.b64encode(der).decode("ascii")
    lines = [encoded[index : index + 64] for index in range(0, len(encoded), 64)]
    return ("\n".join([f"-----BEGIN {label}-----", *lines, f"-----END {label}-----"]) + "\n").encode()


# ---------------------------------------------------------------- 请求签名


def format_beijing(moment: datetime) -> str:
    """支付宝所有时间都是不带时区标记的北京时间。"""
    aware = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return aware.astimezone(BEIJING).strftime(BEIJING_FORMAT)


def signed_params(
    config: AlipayConfig,
    method: str,
    biz_content: Mapping[str, Any],
    *,
    now: datetime,
    notify_url: str = "",
    return_url: str = "",
) -> dict[str, str]:
    params = {
        "app_id": config.app_id,
        "method": method,
        "format": "JSON",
        "charset": "utf-8",
        "sign_type": "RSA2",
        "timestamp": format_beijing(now),
        "version": "1.0",
        "biz_content": json.dumps(dict(biz_content), ensure_ascii=False, separators=(",", ":")),
    }
    optional = {"notify_url": notify_url, "return_url": return_url}
    unsigned = {**params, **{key: value for key, value in optional.items() if value}}
    return {**unsigned, "sign": rsa2_sign(config.private_key, sign_content(unsigned))}


def require_order_no(order_no: str) -> str:
    if not ORDER_NO_PATTERN.fullmatch(order_no or ""):
        raise ValueError("order number must be 6-64 characters of letters, digits, _ or -")
    return order_no


def build_page_pay_url(
    config: AlipayConfig,
    *,
    order_no: str,
    amount_cents: int,
    subject: str,
    notify_url: str,
    return_url: str,
    now: datetime,
    expires_at: datetime,
) -> str:
    """签名出浏览器要跳转的支付宝收银台地址；本地签名，不向网关发请求。"""
    if amount_cents <= 0:
        raise ValueError("amount must be positive")
    biz = {
        "out_trade_no": require_order_no(order_no),
        "total_amount": yuan_from_cents(amount_cents),
        "subject": subject,
        "product_code": PAGE_PAY_PRODUCT_CODE,
        # 绝对截止时间：收银台在买家打开时才建交易，相对时长会从那时起算。
        "time_expire": format_beijing(expires_at),
    }
    params = signed_params(
        config, PAGE_PAY_METHOD, biz, now=now, notify_url=notify_url, return_url=return_url
    )
    return f"{config.gateway_url}?{urlencode(params)}"


# ---------------------------------------------------------------- 查单


def query_trade(
    config: AlipayConfig,
    transport: GatewayTransport,
    order_no: str,
    *,
    now: datetime,
) -> TradeRecord:
    """主动查单。只返回经过响应验签、且确实说的是这张订单与这个应用的结果。"""
    biz = {"out_trade_no": require_order_no(order_no)}
    node = _call_gateway(config, transport, TRADE_QUERY_METHOD, biz, now=now)
    if not _echoed_if_present(node, "app_id", config.app_id) or _text(node, "out_trade_no") != order_no:
        raise AlipayGatewayError(f"{TRADE_QUERY_METHOD}: response named another order or application")
    return _trade_record(node)


def _call_gateway(
    config: AlipayConfig,
    transport: GatewayTransport,
    method: str,
    biz: Mapping[str, Any],
    *,
    now: datetime,
) -> dict[str, Any]:
    response = transport.post_form(config.gateway_url, signed_params(config, method, biz, now=now))
    if not 200 <= response.status_code < 300:
        raise AlipayGatewayError(f"{method}: HTTP {response.status_code}")
    body = response.text
    envelope = _decode_json(body, method)
    is_error = "error_response" in envelope
    node_name = "error_response" if is_error else f"{method.replace('.', '_')}_response"
    # 对原始子串验签，而不是重新解析后的节点：重复键会让合法签名覆盖没人读的内容。
    raw = raw_object(body, node_name)
    if raw is None:
        raise AlipayGatewayError(f"{method}: cannot locate signed content")
    if not rsa2_verify(config.alipay_public_key, raw, str(envelope.get("sign") or "")):
        raise AlipayGatewayError(f"{method}: response signature invalid")
    node = _decode_json(raw, method)
    if is_error or node.get("code") != SUCCESS_CODE:
        raise _business_error(method, node)
    return node


def _decode_json(text: str, method: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise AlipayGatewayError(f"{method}: undecodable JSON") from exc
    if not isinstance(value, dict):
        raise AlipayGatewayError(f"{method}: response is not an object")
    return value


def _business_error(method: str, node: Mapping[str, Any]) -> AlipayGatewayError:
    code = str(node.get("code") or "")
    sub_code = str(node.get("sub_code") or "")
    message = f"{method}: {code} {sub_code}".strip()
    if method == TRADE_QUERY_METHOD and sub_code == TRADE_NOT_EXIST:
        return AlipayTradeNotFound(message, sub_code)
    return AlipayGatewayError(message, sub_code)


def _text(node: Mapping[str, Any], key: str) -> str:
    value = node.get(key)
    return value if isinstance(value, str) else ""


def _echoed_if_present(node: Mapping[str, Any], key: str, expected: str) -> bool:
    return key not in node or node.get(key) == expected


def _currency_ok(node: Mapping[str, Any]) -> bool:
    # 国内直连商户按人民币下单，支付宝只在订单指定了币种时才回显；空值视同未回显。
    currency = _text(node, "trans_currency")
    return currency in ("", DOMESTIC_CURRENCY)


def _trade_record(node: Mapping[str, Any]) -> TradeRecord:
    return TradeRecord(
        out_trade_no=_text(node, "out_trade_no"),
        trade_no=_text(node, "trade_no"),
        trade_status=_text(node, "trade_status"),
        total_amount_cents=cents_from_yuan(_text(node, "total_amount")),
        currency_ok=_currency_ok(node),
        gmt_payment=_text(node, "gmt_payment"),
        gmt_refund=_text(node, "gmt_refund"),
        refund_fee=_text(node, "refund_fee"),
    )


# ---------------------------------------------------------------- 异步通知


def verify_notification(config: AlipayConfig, params: Mapping[str, str]) -> TradeRecord:
    """异步通知验签与字段校验。验签只说明是支付宝发的，app_id/seller_id 要自己比对。"""
    signature = params.get("sign") or ""
    signed = {key: value for key, value in params.items() if key not in ("sign", "sign_type")}
    if not rsa2_verify(config.alipay_public_key, sign_content(signed), signature):
        raise AlipayVerificationError("notification signature invalid")
    if params.get("app_id") != config.app_id:
        raise AlipayVerificationError("notification app_id does not match configuration")
    if config.seller_id is not None and params.get("seller_id") != config.seller_id:
        raise AlipayVerificationError("notification seller_id does not match configuration")
    if not _currency_ok(params):
        raise AlipayVerificationError("notification currency is not CNY")
    if not params.get("out_trade_no"):
        raise AlipayVerificationError("notification carries no out_trade_no")
    record = _trade_record(params)
    if record.trade_status in PAID_TRADE_STATUSES and not record.is_paid:
        raise AlipayVerificationError("paid notification lacks trade_no or total_amount")
    return record
