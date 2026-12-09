from __future__ import annotations

import os
import secrets
import threading
import time
from typing import Annotated

from fastapi import Header, HTTPException, Request
from fastapi.responses import JSONResponse

from .write_limits import (
    ADMIN_FAILURE_LIMIT,
    ADMIN_FAILURE_WINDOW_SECONDS,
    request_network_key,
)


AUTH_DETAIL = "admin authorization required"
AUTH_SCHEME = "LotteryAdmin"
ADMIN_TOKEN_HEADER = "X-Lottery-Admin-Token"
_ADMIN_FAILURES: dict[str, list[float]] = {}
_ADMIN_FAILURE_LOCK = threading.Lock()


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=AUTH_DETAIL,
        headers={"WWW-Authenticate": AUTH_SCHEME},
    )


def admin_token_is_valid(supplied_token: str | None, expected_token: str | None = None) -> bool:
    expected = (
        os.getenv("LOTTERY_LUCK_ADMIN_TOKEN", "")
        if expected_token is None
        else expected_token
    ).strip()
    supplied = (supplied_token or "").strip()
    if not expected or not supplied:
        return False
    return secrets.compare_digest(expected, supplied)


def note_admin_failure(bucket: str) -> bool:
    """记录一次猜错。还在限额内返回 True。"""
    now = time.time()
    cutoff = now - ADMIN_FAILURE_WINDOW_SECONDS
    with _ADMIN_FAILURE_LOCK:
        recent = [stamp for stamp in _ADMIN_FAILURES.get(bucket, []) if stamp > cutoff]
        if len(recent) >= ADMIN_FAILURE_LIMIT:
            _ADMIN_FAILURES[bucket] = recent
            return False
        recent.append(now)
        _ADMIN_FAILURES[bucket] = recent
        return True


def admin_block(request: Request, supplied_token: str | None = None) -> HTTPException | None:
    """口令正确直接通过。只有非空口令猜错才计数，空口令仍是 401。"""
    token = request.headers.get(ADMIN_TOKEN_HEADER) if supplied_token is None else supplied_token
    if admin_token_is_valid(token):
        return None
    if str(token or "").strip() and not note_admin_failure(request_network_key(request)):
        return HTTPException(
            status_code=429,
            detail="write rate limit exceeded",
            headers={"Retry-After": str(ADMIN_FAILURE_WINDOW_SECONDS)},
        )
    return _unauthorized()


def reject_admin_request(request: Request) -> JSONResponse | None:
    blocked = admin_block(request)
    if blocked is None:
        return None
    return JSONResponse(
        {"detail": blocked.detail},
        status_code=blocked.status_code,
        headers=dict(blocked.headers or {}),
    )


def require_admin(
    request: Request,
    x_lottery_admin_token: Annotated[
        str | None,
        Header(alias=ADMIN_TOKEN_HEADER),
    ] = None,
) -> None:
    # 前缀中间件已经挡过 /api/admin/。这里保留，避免以后有路由挂在前缀外面。
    blocked = admin_block(request, x_lottery_admin_token)
    if blocked is not None:
        raise blocked
