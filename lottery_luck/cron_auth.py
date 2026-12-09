"""定时任务的共享密钥校验。比较时不因内容不同而提前返回。"""

from __future__ import annotations

import hmac
import os


def cron_authorized(authorization: str | None, secret: str | None = None) -> bool:
    expected_secret = os.getenv("CRON_SECRET", "") if secret is None else secret
    if not expected_secret or authorization is None:
        return False
    return hmac.compare_digest(authorization, f"Bearer {expected_secret}")
