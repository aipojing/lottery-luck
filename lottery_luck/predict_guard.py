"""收费起盘在调用模型前的可用性检查。"""

from __future__ import annotations

from fastapi import HTTPException

from . import payments
from .ai_features import ai_is_configured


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
