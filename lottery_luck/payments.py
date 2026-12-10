"""起盘按次收费：配置、下单、结算与起盘资格的扣除/退回。

入账规则（与 aipojing billing 一致）：
* 回跳地址上的参数不能证明已付款；只认服务端验签后的异步通知，或服务端主动查单。
* 查单返回 `ACQ.TRADE_NOT_EXIST`（买家还没付）不入账。
* 入账前核对：订单号、金额（整数分完全相等）、app_id（及配置了的 seller_id）、人民币、
  交易状态为 TRADE_SUCCESS / TRADE_FINISHED、带支付宝交易号。
* 入账是 pending → paid 的条件 UPDATE，重复通知或通知与查单并发都只会入账一次。
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Callable, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import alipay
from .alipay import AlipayConfig, GatewayTransport, TradeRecord
from .config import env_flag
from .payment_store import STATUS_PAID, STATUS_PENDING, STATUS_USED, TRADE_SUFFIX_PATTERN

LOGGER = logging.getLogger(__name__)

ENV_ENABLED = "LOTTERY_LUCK_PAYMENT_ENABLED"
ENV_NOTIFY_BASE_URL = "LOTTERY_LUCK_PAYMENT_NOTIFY_BASE_URL"
ENV_RETURN_URL = "LOTTERY_LUCK_PAYMENT_RETURN_URL"
ENV_PRICE_CENTS = "LOTTERY_LUCK_PREDICT_PRICE_CENTS"
DEFAULT_PRICE_CENTS = 100
MAX_PRICE_CENTS = 100_000
NOTIFY_PATH = "/api/payments/alipay/notify"
RETURN_ORDER_PARAM = "payment_order"
ORDER_NO_PREFIX = "LL"
ORDER_SUBJECT = "数运合参 · 单次起盘"
ORDER_TTL = timedelta(minutes=30)
QUERY_MIN_INTERVAL = timedelta(seconds=3)
CLIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,96}$")
RESERVED_CLIENT_IDS = frozenset({"client-session"})
_PRICE_PATTERN = re.compile(r"^\d{1,9}$")
_ENV_NAMES = (
    ENV_NOTIFY_BASE_URL,
    ENV_RETURN_URL,
    ENV_PRICE_CENTS,
    alipay.ENV_APP_ID,
    alipay.ENV_PRIVATE_KEY,
    alipay.ENV_PUBLIC_KEY,
    alipay.ENV_GATEWAY_URL,
    alipay.ENV_SELLER_ID,
)


class PaymentConfigError(Exception):
    """收费已开启但配置不完整；消息只点名环境变量。"""


class PaymentRequired(Exception):
    def __init__(self, price_cents: int) -> None:
        super().__init__("payment required")
        self.price_cents = price_cents


class PredictRetryExhausted(Exception):
    """该客户所有已付订单的起盘重试名额都用完了。"""


@dataclass(frozen=True)
class PaymentSettings:
    price_cents: int
    notify_url: str
    return_url: str
    alipay: AlipayConfig


# ---------------------------------------------------------------- 配置


def payment_enabled() -> bool:
    return env_flag(ENV_ENABLED, False)


def predict_price_cents(environ: Mapping[str, str] | None = None) -> int:
    raw = ((environ if environ is not None else os.environ).get(ENV_PRICE_CENTS) or "").strip()
    if not raw:
        return DEFAULT_PRICE_CENTS
    if not _PRICE_PATTERN.fullmatch(raw) or not 0 < int(raw) <= MAX_PRICE_CENTS:
        raise PaymentConfigError(f"{ENV_PRICE_CENTS} must be an integer between 1 and {MAX_PRICE_CENTS}")
    return int(raw)


def load_payment_settings() -> PaymentSettings:
    """读取当前进程环境；同一组取值只解析一次密钥。"""
    return _cached_settings(tuple((os.environ.get(name) or "") for name in _ENV_NAMES))


@lru_cache(maxsize=4)
def _cached_settings(values: tuple[str, ...]) -> PaymentSettings:
    environ = dict(zip(_ENV_NAMES, values))
    try:
        alipay_config = alipay.load_alipay_config(environ)
    except alipay.AlipayConfigError as exc:
        raise PaymentConfigError(str(exc)) from exc
    notify_base = _required_url(environ, ENV_NOTIFY_BASE_URL, https_only=True)
    return_url = _required_url(environ, ENV_RETURN_URL, https_only=False)
    return PaymentSettings(
        price_cents=predict_price_cents(environ),
        notify_url=notify_base.rstrip("/") + NOTIFY_PATH,
        return_url=return_url,
        alipay=alipay_config,
    )


def _required_url(environ: Mapping[str, str], name: str, *, https_only: bool) -> str:
    value = (environ.get(name) or "").strip()
    allowed = ("https://",) if https_only else ("https://", "http://")
    if not value.startswith(allowed):
        scheme = "https://" if https_only else "http(s)://"
        raise PaymentConfigError(f"{name} must be set to an {scheme} address")
    return value


# ---------------------------------------------------------------- 工具


def is_reserved_client_id(raw: str | None) -> bool:
    return str(raw or "").strip() in RESERVED_CLIENT_IDS


def valid_client_id(raw: str | None) -> str | None:
    value = str(raw or "").strip()
    if is_reserved_client_id(value) or not CLIENT_ID_PATTERN.fullmatch(value):
        return None
    return value


def new_order_no(now: datetime) -> str:
    """LL + UTC 秒级时间 + 12 位随机十六进制，共 28 位，满足支付宝 out_trade_no 约束。"""
    return f"{ORDER_NO_PREFIX}{now.astimezone(timezone.utc):%Y%m%d%H%M%S}{secrets.token_hex(6)}"


def return_url_for(base: str, order_no: str) -> str:
    parts = urlsplit(base)
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key != RETURN_ORDER_PARAM
    ]
    return urlunsplit(parts._replace(query=urlencode([*query, (RETURN_ORDER_PARAM, order_no)])))


def recover_order(
    repo: Any,
    order_no: str,
    client_id: str,
    trade_suffix: str,
    now: datetime,
) -> dict[str, Any] | None:
    """凭订单号加支付宝交易号尾号（至少 6 位）把已支付订单转到当前浏览器。

    任何不匹配都返回 None，避免暴露订单是否存在。
    """
    normalized = str(order_no or "").strip()
    suffix = str(trade_suffix or "").strip()
    if not alipay.ORDER_NO_PATTERN.fullmatch(normalized):
        return None
    if not TRADE_SUFFIX_PATTERN.fullmatch(suffix):
        return None
    return repo.rebind_payment_order(
        order_no=normalized,
        client_id=client_id,
        trade_suffix=suffix,
        now=now,
    )


def public_order(order: Mapping[str, Any]) -> dict[str, Any]:
    status = str(order.get("status") or "")
    if order.get("refunded_at"):
        status = "refunded"
    elif status == STATUS_PENDING and order.get("closed_at"):
        status = "closed"
    return {
        "order_no": order["order_no"],
        "status": status,
        "amount_cents": int(order["amount_cents"]),
        "amount_yuan": alipay.yuan_from_cents(int(order["amount_cents"])),
    }


def admin_order(order: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **public_order(order),
        "created_at": order.get("created_at"),
        "paid_at": order.get("paid_at"),
        "alipay_trade_no": order.get("alipay_trade_no"),
        "client_id": order.get("client_id"),
    }


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- 下单与结算


def create_order(
    repo: Any,
    settings: PaymentSettings,
    client_id: str,
    now: datetime,
) -> tuple[dict[str, Any], str]:
    order_no = new_order_no(now)
    order = repo.create_payment_order(
        order_no=order_no, client_id=client_id, amount_cents=settings.price_cents, now=now
    )
    pay_url = alipay.build_page_pay_url(
        settings.alipay,
        order_no=order_no,
        amount_cents=settings.price_cents,
        subject=ORDER_SUBJECT,
        notify_url=settings.notify_url,
        return_url=return_url_for(settings.return_url, order_no),
        now=now,
        expires_at=now + ORDER_TTL,
    )
    return order, pay_url


def _query_due(order: Mapping[str, Any], now: datetime) -> bool:
    checked = order.get("checked_at")
    if not checked:
        return True
    try:
        return now - datetime.fromisoformat(str(checked)) >= QUERY_MIN_INTERVAL
    except ValueError:
        return True


def refresh_pending_order(
    repo: Any,
    settings: PaymentSettings,
    transport: GatewayTransport,
    order: Mapping[str, Any],
    now: datetime,
) -> tuple[dict[str, Any], str]:
    """查一笔订单。第二个值是 paid、used、unpaid、refunded 或 unknown。

    只有支付宝明确说交易已关闭，或过了支付有效期仍说交易不存在，才是 unpaid，
    这时才可以新建订单。
    查单失败、还没到复查间隔、买家仍在付款，都是 unknown。
    """
    status = str(order.get("status") or "")
    if order.get("refunded_at"):
        return dict(order), "refunded"
    if status == STATUS_PENDING and order.get("closed_at"):
        return dict(order), "unpaid"
    if status in {STATUS_PAID, STATUS_USED}:
        return dict(order), status
    if status != STATUS_PENDING or not _query_due(order, now):
        return dict(order), "unknown"
    repo.record_payment_order_check(order["order_no"], now=now)
    try:
        record = alipay.query_trade(settings.alipay, transport, order["order_no"], now=now)
    except alipay.AlipayTradeNotFound:
        # 买家打开收银台但还没付款时也是交易不存在；有效期内可能还会付，只能算确认中。
        current = repo.get_payment_order(order["order_no"]) or dict(order)
        return current, "unpaid" if _payment_window_over(order, now) else "unknown"
    except alipay.AlipayGatewayError as exc:
        LOGGER.warning(
            "alipay trade query failed order_no=%s sub_code=%s reason=%s",
            order["order_no"], exc.sub_code, exc,
        )
        current = repo.get_payment_order(order["order_no"]) or dict(order)
        return current, "unknown"
    if record.is_paid:
        settle_trade(repo, order, record, now)
        current = repo.get_payment_order(order["order_no"]) or dict(order)
        confirmed = str(current.get("status") or "")
        if confirmed in {STATUS_PAID, STATUS_USED}:
            return current, confirmed
        return current, "unknown"
    current = repo.get_payment_order(order["order_no"]) or dict(order)
    if record.trade_status == "TRADE_CLOSED":
        return current, "unpaid"
    return current, "unknown"


def _payment_window_over(order: Mapping[str, Any], now: datetime) -> bool:
    """订单创建满支付有效期（ORDER_TTL）。创建时间读不出来时按未满处理，宁可多确认。"""
    try:
        created = datetime.fromisoformat(str(order.get("created_at") or ""))
    except ValueError:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return now - created >= ORDER_TTL


def _trade_matches_order(order: Mapping[str, Any], record: TradeRecord) -> bool:
    return (
        record.is_paid
        and record.out_trade_no == order["order_no"]
        and record.total_amount_cents == int(order["amount_cents"])
    )


def settle_trade(
    repo: Any,
    order: Mapping[str, Any],
    record: TradeRecord,
    now: datetime,
) -> bool:
    """把一笔已验签的支付记到订单上。返回 True 表示该支付已被接受（含此前已入账）。"""
    if not _trade_matches_order(order, record):
        LOGGER.error(
            "alipay payment does not match order order_no=%s order_cents=%s reported_cents=%s status=%s",
            order["order_no"], order["amount_cents"], record.total_amount_cents, record.trade_status,
        )
        return False
    if repo.mark_payment_order_paid(order["order_no"], trade_no=record.trade_no, now=now):
        LOGGER.info("payment order settled order_no=%s", order["order_no"])
        return True
    current = repo.get_payment_order(order["order_no"]) or {}
    stored_trade_no = current.get("alipay_trade_no")
    if stored_trade_no and stored_trade_no != record.trade_no:
        # 同一订单上的第二笔付款无法入账。应答 success，避免支付宝无限重试；需人工处理。
        LOGGER.error(
            "a second alipay payment arrived for a settled order order_no=%s; needs a person",
            order["order_no"],
        )
        return True
    if current.get("status") in {STATUS_PAID, STATUS_USED} and stored_trade_no == record.trade_no:
        return True
    if current.get("refunded_at"):
        # 已退款的订单不再入账。应答 success，让支付宝停止重试。
        LOGGER.warning("payment arrived for a refunded order order_no=%s; not settled", order["order_no"])
        return True
    LOGGER.error(
        "payment order remained unsettled order_no=%s status=%s",
        order["order_no"],
        current.get("status"),
    )
    return False


def handle_notification(
    repo: Any,
    settings: PaymentSettings,
    params: Mapping[str, str],
    now: datetime,
) -> bool:
    """异步通知。返回 True 时应答 success，否则应答 fail 让支付宝重试。"""
    try:
        record = alipay.verify_notification(settings.alipay, params)
    except alipay.AlipayVerificationError as exc:
        LOGGER.warning("alipay notification rejected: %s", exc)
        return False
    order = repo.get_payment_order(record.out_trade_no)
    if order is None:
        LOGGER.error("alipay notification for unknown order order_no=%s", record.out_trade_no)
        return False
    if record.trade_status == "TRADE_CLOSED":
        _close_or_refund(repo, order, record, now)
        return True
    if not record.is_paid:
        # WAIT_BUYER_PAY 等尚未付款的通知：确认收到，不入账。
        return True
    return settle_trade(repo, order, record, now)


def _close_or_refund(
    repo: Any,
    order: Mapping[str, Any],
    record: TradeRecord,
    now: datetime,
) -> None:
    """交易关闭。付过款再退款的标退款（待付订单也标，防止之后重试的成功通知入账）；
    没有付款痕迹的待付订单只标关闭，之后真的到账仍可入账。"""
    status = str(order.get("status") or "")
    order_no = str(order["order_no"])
    stored_trade_no = str(order.get("alipay_trade_no") or "")
    if record.trade_no and stored_trade_no and record.trade_no != stored_trade_no:
        LOGGER.warning(
            "alipay close notice names another trade_no order_no=%s; not marked refunded",
            order_no,
        )
        return
    if status in {STATUS_PAID, STATUS_USED} or (status == STATUS_PENDING and record.shows_payment):
        repo.mark_payment_order_refunded(order_no, now=now)
        LOGGER.info("payment order refunded order_no=%s status=%s", order_no, status)
        return
    if status == STATUS_PENDING:
        repo.mark_payment_order_closed(order_no, now=now)


# ---------------------------------------------------------------- 起盘资格


MAX_SKIPPED_CLAIMS = 10


def claim_predict_credit(
    repo: Any,
    raw_client_id: str | None,
    exhausted: Callable[[str], bool] | None = None,
) -> str | None:
    """开启收费时原子地消耗一次资格并返回订单号；未开启收费返回 None。

    exhausted 判定某笔订单的重试名额已用完：这样的订单退回后跳过，改用下一笔。
    全部已付订单都用完名额时抛 PredictRetryExhausted，一笔都没有时抛 PaymentRequired。
    """
    if not payment_enabled():
        return None
    price = predict_price_cents()
    client_id = valid_client_id(raw_client_id)
    if client_id is None:
        raise PaymentRequired(price)
    skipped: frozenset[str] = frozenset()
    for _ in range(MAX_SKIPPED_CLAIMS + 1):
        order_no = repo.claim_prediction_credit(client_id, exclude=skipped)
        if order_no is None:
            break
        if exhausted is None or not exhausted(order_no):
            return order_no
        release_predict_credit(repo, order_no)
        skipped = skipped | {order_no}
    if skipped:
        raise PredictRetryExhausted()
    raise PaymentRequired(price)


def attach_paid_result(repo: Any, order_no: str | None, payload: dict[str, Any]) -> dict[str, Any]:
    """成功起盘后按订单号落库。写不进去就抛错，让调用方退回次数。"""
    if not order_no:
        return payload
    order = repo.get_payment_order(order_no) or {}
    client_id = str(order.get("client_id") or "")
    enriched = {**payload, "payment_order_no": order_no}
    if not client_id or not repo.save_prediction_result(order_no, client_id, enriched):
        raise RuntimeError("prediction result was not stored")
    return enriched


RESULT_RETENTION = timedelta(days=30)


def prune_old_results(repo: Any, now: datetime) -> int:
    """起盘结果只保留 RESULT_RETENTION 用于找回。清理失败只记日志，不影响对账。"""
    cutoff = (now - RESULT_RETENTION).astimezone(timezone.utc).isoformat(timespec="seconds")
    try:
        return repo.prune_prediction_results(cutoff)
    except Exception:
        LOGGER.exception("prediction result pruning failed")
        return 0


RECONCILE_MIN_AGE = timedelta(minutes=15)
RECONCILE_PAGE = 100
# 对账 cron 每天只跑一次，单次要能清完一天的积压；Vercel 函数时限 300 秒，留出余量。
RECONCILE_TIME_BUDGET_SECONDS = 240.0


def reconcile_pending_orders(
    repo: Any,
    settings: PaymentSettings,
    transport: GatewayTransport,
    now: datetime,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """通知没到时，主动向支付宝核对超时仍待付的订单。已付入账，关闭或超时则标记关闭。

    没有回看下限：所有创建满 RECONCILE_MIN_AGE 的待付订单都会被查到。按游标分页，
    查不动的订单不会挡住后面的；剩余时间不够再查一笔时停下，下次再续。
    """
    cutoff = (now - RECONCILE_MIN_AGE).astimezone(timezone.utc).isoformat(timespec="seconds")
    deadline = clock() + RECONCILE_TIME_BUDGET_SECONDS - alipay.GATEWAY_TIMEOUT_SECONDS
    outcomes: list[str] = []
    cursor: tuple[str, str] | None = None
    truncated = False
    while not truncated:
        page = repo.list_stale_pending_orders(cutoff, limit=RECONCILE_PAGE, after=cursor)
        for order in page:
            if clock() > deadline:
                truncated = True
                break
            outcomes = [*outcomes, _reconcile_one(repo, settings, transport, order, now)]
        if truncated or len(page) < RECONCILE_PAGE:
            break
        cursor = (str(page[-1]["created_at"]), str(page[-1]["order_no"]))
    if truncated:
        LOGGER.warning("reconcile stopped at time budget checked=%s", len(outcomes))
    return {
        "checked": len(outcomes),
        "settled": outcomes.count("paid"),
        "closed": outcomes.count("closed"),
        "skipped": len(outcomes) - outcomes.count("paid") - outcomes.count("closed"),
        "truncated": truncated,
    }


def _reconcile_one(
    repo: Any,
    settings: PaymentSettings,
    transport: GatewayTransport,
    order: Mapping[str, Any],
    now: datetime,
) -> str:
    try:
        created = datetime.fromisoformat(str(order.get("created_at") or ""))
    except ValueError:
        return "skipped"
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    aged_out = now - created >= ORDER_TTL
    try:
        record = alipay.query_trade(settings.alipay, transport, order["order_no"], now=now)
    except alipay.AlipayTradeNotFound:
        return _close_if_aged(repo, order, now, aged_out)
    except alipay.AlipayGatewayError as exc:
        LOGGER.warning("reconcile query failed order_no=%s reason=%s", order["order_no"], exc)
        return "skipped"
    if record.is_paid:
        settle_trade(repo, order, record, now)
        current = repo.get_payment_order(order["order_no"]) or {}
        return "paid" if current.get("status") in {STATUS_PAID, STATUS_USED} else "skipped"
    if record.trade_status == "TRADE_CLOSED" or aged_out:
        repo.mark_payment_order_closed(str(order["order_no"]), now=now)
        return "closed"
    return "skipped"


def _close_if_aged(repo: Any, order: Mapping[str, Any], now: datetime, aged_out: bool) -> str:
    if not aged_out:
        return "skipped"
    repo.mark_payment_order_closed(str(order["order_no"]), now=now)
    return "closed"


def release_predict_credit(repo: Any, order_no: str | None) -> None:
    """起盘失败时退回资格。退回失败只记日志，不掩盖原本的错误。"""
    if not order_no:
        return
    try:
        if not repo.release_prediction_credit(order_no):
            LOGGER.error("prediction credit was not in use when releasing order_no=%s", order_no)
    except Exception:
        LOGGER.exception("prediction credit release failed order_no=%s", order_no)
