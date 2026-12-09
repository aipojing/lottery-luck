"""收费起盘在调用模型前的可用性检查，以及起盘重试限额。"""

from __future__ import annotations

import os
from typing import Any

from fastapi import HTTPException, Request

from . import payments
from .ai_features import ai_is_configured
from .write_limits import (
    PREDICT_REFUND_LIMIT,
    PREDICT_REFUND_WINDOW_SECONDS,
    WriteRateLimitExceeded,
    enforce_request_write_limits,
)


PREDICT_REFUND_DETAIL = "这张订单的重试次数已用完，请稍后再试。"
_LIMITED_VERCEL_ENVS = {"preview", "production"}


def ensure_paid_ai_available() -> None:
    if not payments.payment_enabled() or ai_is_configured():
        return
    raise HTTPException(
        status_code=503,
        detail={
            "code": "AI_SERVICE_UNAVAILABLE",
            "message": "AI 服务暂时不可用，请稍后重试。",
        },
    )


def model_calls_allowed() -> bool:
    """预览环境未开启收费时，不使用密钥调用模型。"""
    if os.getenv("VERCEL_ENV", "").strip().lower() != "preview":
        return True
    return payments.payment_enabled()


def predict_rate_limit_applies() -> bool:
    if payments.payment_enabled():
        return True
    return os.getenv("VERCEL_ENV", "").strip().lower() in _LIMITED_VERCEL_ENVS


def enforce_predict_rate_limit(repo: Any, request: Request, client_id: str) -> None:
    if not predict_rate_limit_applies():
        return
    try:
        enforce_request_write_limits(
            repo,
            request,
            client_id=client_id or "anonymous",
            category="predict",
        )
    except WriteRateLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail="write rate limit exceeded",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


def predict_refund_exhausted(repo: Any, order_no: str | None) -> bool:
    return _refund_slot(repo, order_no, peek=True) is False


def take_predict_refund(repo: Any, order_no: str | None) -> bool:
    """占用一次退回名额。没有订单或仓库不计数时视为可以退回。"""
    return _refund_slot(repo, order_no, peek=False) is not False


def refund_retry_exception() -> HTTPException:
    return HTTPException(
        status_code=429,
        detail=PREDICT_REFUND_DETAIL,
        headers={"Retry-After": str(PREDICT_REFUND_WINDOW_SECONDS)},
    )


def _refund_slot(repo: Any, order_no: str | None, *, peek: bool) -> bool | None:
    consume = getattr(repo, "consume_write_limit", None)
    if not callable(consume) or not order_no:
        return None
    try:
        return bool(
            consume(
                scope="predict-refund",
                bucket_key=order_no,
                limit=PREDICT_REFUND_LIMIT,
                window_seconds=PREDICT_REFUND_WINDOW_SECONDS,
                peek=peek,
            )
        )
    except TypeError:
        return None
