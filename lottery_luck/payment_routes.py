"""按次付费接口。收费关闭（默认）时除状态查询外全部 404，与历史行为一致。"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Callable
from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse

from . import alipay, payments
from .admin_auth import require_admin
from .alipay import GatewayTransport, HttpxGatewayTransport
from .cron_auth import cron_authorized
from .plan_routes import get_repository
from .repository import LotteryRepository
from .write_limits import WriteRateLimitExceeded, enforce_request_write_limits

LOGGER = logging.getLogger(__name__)
NO_STORE = "no-store"
NOTIFY_MAX_BYTES = 16_384
PAYMENT_UNAVAILABLE_MESSAGE = "支付暂不可用，请稍后再试。"

router = APIRouter()
ClientIdHeader = Annotated[str | None, Header(alias="X-Lottery-Client-Id")]
Repo = Annotated[LotteryRepository, Depends(get_repository)]


def get_alipay_transport() -> GatewayTransport:
    """支付宝网关传输。测试通过 dependency_overrides 注入假网关。"""
    return HttpxGatewayTransport()


def require_payment_enabled() -> None:
    if not payments.payment_enabled():
        raise HTTPException(status_code=404, detail="Not Found")


def payment_unavailable(exc: Exception) -> HTTPException:
    LOGGER.error("payment configuration invalid: %s", exc)
    return HTTPException(
        status_code=503,
        detail={"code": "PAYMENT_UNAVAILABLE", "message": PAYMENT_UNAVAILABLE_MESSAGE},
    )


def payment_required_exception(price_cents: int) -> HTTPException:
    price_yuan = alipay.yuan_from_cents(price_cents)
    return HTTPException(
        status_code=402,
        detail={
            "code": "PAYMENT_REQUIRED",
            "message": f"本次起盘需支付 ¥{price_yuan}，支付完成后即可起盘。",
            "price_cents": price_cents,
            "price_yuan": price_yuan,
        },
    )


def claim_paid_prediction(
    repo: LotteryRepository,
    raw_client_id: str | None,
    exhausted: Callable[[str], bool] | None = None,
) -> str | None:
    """供 /api/predict 使用：开启收费时消耗一次资格，没有则 402；关闭收费返回 None。

    重试名额用完的订单由 exhausted 判定并跳过；全部用完时 PredictRetryExhausted 原样抛出。
    """
    try:
        return payments.claim_predict_credit(repo, raw_client_id, exhausted)
    except payments.PaymentRequired as exc:
        raise payment_required_exception(exc.price_cents) from exc
    except payments.PaymentConfigError as exc:
        raise payment_unavailable(exc) from exc


def _settings() -> payments.PaymentSettings:
    try:
        return payments.load_payment_settings()
    except payments.PaymentConfigError as exc:
        raise payment_unavailable(exc) from exc


def _require_client_id(raw: str | None) -> str:
    client_id = payments.valid_client_id(raw)
    if client_id is None:
        raise HTTPException(status_code=400, detail="X-Lottery-Client-Id is required")
    return client_id


@router.get("/api/payments/status")
def payment_status(repo: Repo, response: Response, x_lottery_client_id: ClientIdHeader = None) -> dict[str, Any]:
    response.headers["Cache-Control"] = NO_STORE
    if not payments.payment_enabled():
        return {"enabled": False, "price_cents": None, "price_yuan": None, "available_credits": 0}
    try:
        price_cents = payments.predict_price_cents()
    except payments.PaymentConfigError as exc:
        raise payment_unavailable(exc) from exc
    client_id = payments.valid_client_id(x_lottery_client_id)
    return {
        "enabled": True,
        "price_cents": price_cents,
        "price_yuan": alipay.yuan_from_cents(price_cents),
        "available_credits": repo.available_prediction_credits(client_id) if client_id else 0,
        "recoverable_order_no": repo.latest_prediction_order_no(client_id) if client_id else None,
    }


@router.post(
    "/api/payments/orders",
    status_code=201,
    dependencies=[Depends(require_payment_enabled)],
)
def create_payment_order(
    request: Request,
    repo: Repo,
    response: Response,
    x_lottery_client_id: ClientIdHeader = None,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = NO_STORE
    client_id = _require_client_id(x_lottery_client_id)
    settings = _settings()
    try:
        enforce_request_write_limits(repo, request, client_id=client_id, category="payments")
    except WriteRateLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail="write rate limit exceeded",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    order, pay_url = payments.create_order(repo, settings, client_id, payments.utc_now())
    LOGGER.info("payment order created order_no=%s", order["order_no"])
    return {"order": payments.public_order(order), "pay_url": pay_url}


@router.get(
    "/api/payments/orders/{order_no}",
    dependencies=[Depends(require_payment_enabled)],
)
def get_payment_order(
    order_no: str,
    repo: Repo,
    response: Response,
    transport: Annotated[GatewayTransport, Depends(get_alipay_transport)],
    x_lottery_client_id: ClientIdHeader = None,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = NO_STORE
    client_id = _require_client_id(x_lottery_client_id)
    order = _owned_order(repo, order_no, client_id)
    fresh, confirmed = payments.refresh_pending_order(
        repo, _settings(), transport, order, payments.utc_now()
    )
    return {
        "order": payments.public_order(fresh),
        "available_credits": repo.available_prediction_credits(client_id),
        "payment_confirmed": confirmed,
    }


@router.get(
    "/api/payments/orders/{order_no}/result",
    dependencies=[Depends(require_payment_enabled)],
)
def get_prediction_result(
    order_no: str,
    repo: Repo,
    response: Response,
    x_lottery_client_id: ClientIdHeader = None,
) -> dict[str, Any]:
    """按订单号取回已落库的起盘结果。他人订单与没有结果的订单都是 404。"""
    response.headers["Cache-Control"] = NO_STORE
    client_id = _require_client_id(x_lottery_client_id)
    order = _owned_order(repo, order_no, client_id)
    if order["status"] != "used":
        raise HTTPException(status_code=404, detail="order not found")
    stored = repo.get_prediction_result(order_no)
    if stored is None or stored["client_id"] != client_id:
        raise HTTPException(status_code=404, detail="order not found")
    return {"order_no": order_no, "prediction": stored["payload"]}


class RecoverPaymentRequest(BaseModel):
    order_no: str = ""
    trade_suffix: str = ""


@router.post(
    "/api/payments/recover",
    dependencies=[Depends(require_payment_enabled)],
)
def recover_payment_order(
    body: RecoverPaymentRequest,
    request: Request,
    repo: Repo,
    response: Response,
    x_lottery_client_id: ClientIdHeader = None,
) -> dict[str, Any]:
    """把已支付订单转到当前浏览器。找不到、未支付、尾号不对都返回同一个 404。"""
    response.headers["Cache-Control"] = NO_STORE
    client_id = _require_client_id(x_lottery_client_id)
    try:
        enforce_request_write_limits(repo, request, client_id=client_id, category="payment-recover")
    except WriteRateLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail="write rate limit exceeded",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    recovered = payments.recover_order(
        repo, body.order_no, client_id, body.trade_suffix, payments.utc_now()
    )
    if recovered is None:
        raise HTTPException(status_code=404, detail="order not found")
    stored = repo.get_prediction_result(recovered["order_no"])
    has_result = bool(
        stored is not None
        and stored["client_id"] == client_id
        and recovered["status"] == "used"
    )
    return {
        "order": payments.public_order(recovered),
        "available_credits": repo.available_prediction_credits(client_id),
        "has_result": has_result,
    }


def _owned_order(repo: LotteryRepository, order_no: str, client_id: str) -> dict[str, Any]:
    """只允许下单的 client 查询；他人订单与不存在的订单一律 404，不暴露是否存在。"""
    if not alipay.ORDER_NO_PATTERN.fullmatch(order_no or ""):
        raise HTTPException(status_code=404, detail="order not found")
    order = repo.get_payment_order(order_no)
    if order is None or order["client_id"] != client_id:
        raise HTTPException(status_code=404, detail="order not found")
    return order


@router.post("/api/payments/alipay/notify")
async def alipay_notify(request: Request, repo: Repo) -> PlainTextResponse:
    """支付宝异步通知：只有应答体恰好是纯文本 success 才会停止重试。"""
    params = _notification_params(await request.body())
    if params is None:
        return PlainTextResponse("fail", status_code=400)
    try:
        settings = payments.load_payment_settings()
    except payments.PaymentConfigError as exc:
        LOGGER.error("payment configuration invalid: %s", exc)
        return PlainTextResponse("fail", status_code=503)
    accepted = await run_in_threadpool(
        payments.handle_notification, repo, settings, params, payments.utc_now()
    )
    if accepted:
        return PlainTextResponse("success")
    return PlainTextResponse("fail", status_code=400)


@router.get("/api/cron/reconcile-payments")
def reconcile_payments(
    repo: Repo,
    transport: Annotated[GatewayTransport, Depends(get_alipay_transport)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> dict[str, Any]:
    """通知丢失后的对账。收费开关关闭时只要支付宝配置还在，就继续入账或关闭。
    顺带清理超过保留期的起盘结果。"""
    if not cron_authorized(authorization):
        raise HTTPException(status_code=401, detail="cron authorization required")
    now = payments.utc_now()
    pruned = payments.prune_old_results(repo, now)
    try:
        settings = payments.load_payment_settings()
    except payments.PaymentConfigError as exc:
        LOGGER.error("payment configuration invalid: %s", exc)
        return {"ok": False, "reason": "payment is not configured", "pruned_results": pruned}
    summary = payments.reconcile_pending_orders(repo, settings, transport, now)
    return {"ok": True, **summary, "pruned_results": pruned}


@router.get("/api/admin/payments/orders", dependencies=[Depends(require_admin)])
def list_admin_payment_orders(repo: Repo, limit: int = 50) -> dict[str, Any]:
    orders = repo.list_payment_orders(limit)
    return {"orders": [payments.admin_order(order) for order in orders]}


@router.post(
    "/api/admin/payments/orders/{order_no}/settle",
    dependencies=[Depends(require_admin)],
)
def settle_admin_payment_order(
    order_no: str,
    repo: Repo,
    transport: Annotated[GatewayTransport, Depends(get_alipay_transport)],
) -> dict[str, Any]:
    """手动补单：只接受支付宝查单确认已支付的结果，不能凭空把订单改成已付。"""
    if not alipay.ORDER_NO_PATTERN.fullmatch(order_no or ""):
        raise HTTPException(status_code=404, detail="order not found")
    order = repo.get_payment_order(order_no)
    if order is None:
        raise HTTPException(status_code=404, detail="order not found")
    if order.get("refunded_at"):
        raise HTTPException(status_code=409, detail="order refunded")
    if order.get("status") in {"paid", "used"}:
        return {"order": payments.admin_order(order)}
    try:
        settings = _settings()
        record = alipay.query_trade(settings.alipay, transport, order_no, now=payments.utc_now())
    except payments.PaymentConfigError as exc:
        raise payment_unavailable(exc) from exc
    except alipay.AlipayTradeNotFound as exc:
        raise HTTPException(status_code=409, detail="order is not paid") from exc
    except alipay.AlipayError as exc:
        LOGGER.warning("admin settle query failed order_no=%s reason=%s", order_no, exc)
        raise HTTPException(status_code=502, detail="alipay query failed") from exc
    if not record.is_paid or not payments.settle_trade(repo, order, record, payments.utc_now()):
        raise HTTPException(status_code=409, detail="order is not paid")
    fresh = repo.get_payment_order(order_no) or order
    return {"order": payments.admin_order(fresh)}


def _notification_params(body: bytes) -> dict[str, str] | None:
    if not body or len(body) > NOTIFY_MAX_BYTES:
        return None
    try:
        pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True)
    except (UnicodeDecodeError, ValueError):
        LOGGER.warning("alipay notification body could not be parsed")
        return None
    params = dict(pairs)
    if len(params) != len(pairs):
        LOGGER.warning("alipay notification repeats a field")
        return None
    return params
