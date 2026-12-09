"""公开筛选、回测、策略和号码池接口的写入限额。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from .payments import valid_client_id
from .plan_routes import get_repository
from .repository import LotteryRepository
from .write_limits import WriteRateLimitExceeded, enforce_request_write_limits


ANONYMOUS_ANALYSIS_CLIENT = "anonymous"


def limit_public_analysis(
    http_request: Request,
    repo: Annotated[LotteryRepository, Depends(get_repository)],
    x_lottery_client_id: Annotated[
        str | None,
        Header(alias="X-Lottery-Client-Id"),
    ] = None,
) -> None:
    client_id = valid_client_id(x_lottery_client_id) or ANONYMOUS_ANALYSIS_CLIENT
    try:
        enforce_request_write_limits(
            repo,
            http_request,
            client_id=client_id,
            category="analysis",
        )
    except WriteRateLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail="write rate limit exceeded",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
