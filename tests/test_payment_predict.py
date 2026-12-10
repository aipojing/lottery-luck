"""起盘按次收费：扣次、失败退次、并发不重复使用、收费关闭时行为不变。"""

from __future__ import annotations

import shutil
import sqlite3
import threading
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from lottery_luck import payment_store
from lottery_luck.ai_features import (
    AiAuthenticationError,
    AiServiceUnavailableError,
    neutral_ai_feature,
)
from lottery_luck.api import app, get_repository
from lottery_luck.config import DB_PATH
from lottery_luck.predictor import PredictionEngine
from lottery_luck.repository import LotteryRepository

CLIENT = "client-predict-0001"
PREDICT_BODY = {"game_key": "ssq", "name": "张三", "birth_date": "1990-05-17"}
NOW = datetime(2026, 12, 8, 4, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def history_db(tmp_path_factory):
    target = tmp_path_factory.mktemp("payment-predict") / "history.sqlite"
    shutil.copy2(DB_PATH, target)
    return target


@pytest.fixture()
def repo(history_db):
    repository = LotteryRepository(history_db)
    with sqlite3.connect(history_db) as connection:
        connection.execute("DROP TABLE IF EXISTS payment_orders")
    return repository


class _QuietProvider:
    def __init__(self, *, api_key, strict_errors):
        pass

    def extract(self, context):
        return neutral_ai_feature()

    def close(self):
        pass


@pytest.fixture()
def paying(monkeypatch, repo):
    monkeypatch.setenv("LOTTERY_LUCK_PAYMENT_ENABLED", "true")
    monkeypatch.delenv("LOTTERY_LUCK_PREDICT_PRICE_CENTS", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.delenv("LOTTERY_LUCK_AI_ENABLED", raising=False)
    monkeypatch.setattr("lottery_luck.api.DeepSeekFlashProvider", _QuietProvider)
    app.dependency_overrides[get_repository] = lambda: repo
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_repository, None)


def _paid_order(repo, order_no, client_id=CLIENT):
    repo.create_payment_order(order_no=order_no, client_id=client_id, amount_cents=100, now=NOW)
    assert repo.mark_payment_order_paid(order_no, trade_no=f"T-{order_no}", now=NOW)


def _status(repo, order_no):
    return repo.get_payment_order(order_no)["status"]


def _predict(client, client_id=CLIENT):
    headers = {"X-Lottery-Client-Id": client_id} if client_id else {}
    return client.post("/api/predict", json=PREDICT_BODY, headers=headers)


def test_predict_without_paid_order_returns_402(paying, repo):
    response = _predict(paying)

    assert response.status_code == 402
    detail = response.json()["detail"]
    assert detail["code"] == "PAYMENT_REQUIRED"
    assert detail["price_cents"] == 100
    assert detail["price_yuan"] == "1.00"


def test_predict_rejects_shared_fallback_client_id(paying, repo):
    response = _predict(paying, client_id="client-session")

    assert response.status_code == 400
    assert repo.available_prediction_credits("client-session") == 0


def test_predict_without_client_id_returns_402(paying, repo):
    _paid_order(repo, "LLnoclient000000000000001")
    assert _predict(paying, client_id=None).status_code == 402
    assert _status(repo, "LLnoclient000000000000001") == "paid"


def test_pending_order_is_not_a_credit(paying, repo):
    repo.create_payment_order(order_no="LLpending0000000000000001", client_id=CLIENT,
                              amount_cents=100, now=NOW)
    assert _predict(paying).status_code == 402


def test_predict_consumes_exactly_one_paid_order(paying, repo):
    _paid_order(repo, "LLpaid00000000000000000001")
    _paid_order(repo, "LLpaid00000000000000000002")

    response = _predict(paying)

    assert response.status_code == 200
    assert response.json()["numbers"]["main"]
    statuses = sorted(
        _status(repo, no) for no in ("LLpaid00000000000000000001", "LLpaid00000000000000000002")
    )
    assert statuses == ["paid", "used"]
    assert repo.available_prediction_credits(CLIENT) == 1


def test_credit_of_another_client_is_not_usable(paying, repo):
    _paid_order(repo, "LLothers000000000000000001", client_id="client-other-0002")
    assert _predict(paying).status_code == 402
    assert _status(repo, "LLothers000000000000000001") == "paid"


def test_successful_prediction_is_stored_and_readable_by_its_client(paying, repo):
    order_no = "LLstore000000000000000001"
    _paid_order(repo, order_no)

    response = _predict(paying)

    assert response.status_code == 200
    body = response.json()
    assert body["payment_order_no"] == order_no
    assert _status(repo, order_no) == "used"
    fetched = paying.get(
        f"/api/payments/orders/{order_no}/result",
        headers={"X-Lottery-Client-Id": CLIENT},
    )
    assert fetched.status_code == 200
    assert fetched.json()["prediction"]["numbers"] == body["numbers"]
    other = paying.get(
        f"/api/payments/orders/{order_no}/result",
        headers={"X-Lottery-Client-Id": "client-other-0002"},
    )
    assert other.status_code == 404
    status = paying.get("/api/payments/status", headers={"X-Lottery-Client-Id": CLIENT})
    assert status.json()["recoverable_order_no"] == order_no


def test_unstored_prediction_returns_the_credit(paying, repo, monkeypatch):
    order_no = "LLnostore0000000000000001"
    _paid_order(repo, order_no)
    monkeypatch.setattr(repo, "save_prediction_result", lambda *args, **kwargs: False)
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post("/api/predict", json=PREDICT_BODY, headers={"X-Lottery-Client-Id": CLIENT})

    assert response.status_code == 500
    assert _status(repo, order_no) == "paid"
    missing = paying.get(
        f"/api/payments/orders/{order_no}/result",
        headers={"X-Lottery-Client-Id": CLIENT},
    )
    assert missing.status_code == 404


def test_used_order_cannot_be_used_twice(paying, repo):
    _paid_order(repo, "LLonce0000000000000000001")
    assert _predict(paying).status_code == 200
    assert _predict(paying).status_code == 402


@pytest.mark.parametrize(
    ("error", "status_code"),
    [(AiAuthenticationError, 503), (AiServiceUnavailableError, 502)],
)
def test_ai_failure_returns_the_credit(paying, repo, monkeypatch, error, status_code):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "server-test-key")

    class FailingProvider:
        def __init__(self, *, api_key, strict_errors):
            pass

        def extract(self, context):
            raise error("upstream said: secret detail")

        def close(self):
            pass

    monkeypatch.setattr("lottery_luck.api.DeepSeekFlashProvider", FailingProvider)
    _paid_order(repo, "LLaifail00000000000000001")

    response = _predict(paying)

    assert response.status_code == status_code
    assert "secret detail" not in response.text
    assert _status(repo, "LLaifail00000000000000001") == "paid"


class _FailingProvider:
    calls: list = []

    def __init__(self, *, api_key, strict_errors):
        pass

    def extract(self, context):
        _FailingProvider.calls.append(context)
        raise AiServiceUnavailableError("upstream unavailable")

    def close(self):
        pass


def test_credit_is_returned_even_when_the_retry_counter_fails(paying, repo, monkeypatch, caplog):
    def broken_counter(*args, **kwargs):
        raise RuntimeError("limits table unavailable")

    monkeypatch.setattr("lottery_luck.api.DeepSeekFlashProvider", _FailingProvider)
    monkeypatch.setattr("lottery_luck.api.take_predict_refund", broken_counter)
    order_no = "LLcounter0000000000000001"
    _paid_order(repo, order_no)

    with caplog.at_level("ERROR"):
        response = _predict(paying)

    assert response.status_code == 502
    assert _status(repo, order_no) == "paid"
    assert any("refund" in record.getMessage() for record in caplog.records)


def test_value_error_returns_the_credit(paying, repo, monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError("bad input")

    monkeypatch.setattr("lottery_luck.api.PredictionEngine.predict", broken)
    _paid_order(repo, "LLvalue000000000000000001")

    response = _predict(paying)

    assert response.status_code == 400
    assert response.json()["detail"] == "起盘资料没有通过校验。"
    assert "bad input" not in response.text
    assert _status(repo, "LLvalue000000000000000001") == "paid"


def test_paid_predict_without_ai_returns_503_and_keeps_the_credit(paying, repo, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    order_no = "LLnoai0000000000000000001"
    _paid_order(repo, order_no)

    response = _predict(paying)

    assert response.status_code == 503
    assert response.json()["detail"] == {
        "code": "AI_SERVICE_UNAVAILABLE",
        "message": "AI 服务暂时不可用，请稍后重试。",
    }
    assert _status(repo, order_no) == "paid"


def test_paid_predict_with_ai_switch_off_returns_503_and_keeps_the_credit(paying, repo, monkeypatch):
    monkeypatch.setenv("LOTTERY_LUCK_AI_ENABLED", "false")
    order_no = "LLaioff000000000000000001"
    _paid_order(repo, order_no)

    response = _predict(paying)

    assert response.status_code == 503
    assert _status(repo, order_no) == "paid"


def test_predict_rate_limit_returns_429_before_claiming_the_credit(paying, repo, monkeypatch):
    monkeypatch.setattr(repo, "consume_write_limit", lambda **kwargs: False)
    order_no = "LLrate0000000000000000001"
    _paid_order(repo, order_no)

    response = _predict(paying)

    assert response.status_code == 429
    assert response.json() == {"detail": "write rate limit exceeded"}
    assert response.headers["retry-after"]
    assert _status(repo, order_no) == "paid"


def test_same_order_stops_calling_the_model_after_three_refunds(paying, repo, monkeypatch):
    calls = []

    class FailingProvider:
        def __init__(self, *, api_key, strict_errors):
            pass

        def extract(self, context):
            calls.append(context)
            raise AiServiceUnavailableError("upstream unavailable")

        def close(self):
            pass

    monkeypatch.setattr("lottery_luck.api.DeepSeekFlashProvider", FailingProvider)
    order_no = "LLretry000000000000000001"
    _paid_order(repo, order_no)

    for _ in range(3):
        failed = _predict(paying)
        assert failed.status_code == 502
        assert _status(repo, order_no) == "paid"

    blocked = _predict(paying)

    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "这张订单的重试次数已用完，请稍后再试。"
    assert blocked.headers["retry-after"]
    assert _status(repo, order_no) == "paid"
    assert len(calls) == 3


def test_exhausted_order_does_not_block_another_paid_order(paying, repo, monkeypatch):
    _FailingProvider.calls = []
    monkeypatch.setattr("lottery_luck.api.DeepSeekFlashProvider", _FailingProvider)
    first = "LLskip00000000000000000001"
    _paid_order(repo, first)
    for _ in range(3):
        assert _predict(paying).status_code == 502
    later = "LLskip00000000000000000002"
    repo.create_payment_order(order_no=later, client_id=CLIENT, amount_cents=100, now=NOW)
    assert repo.mark_payment_order_paid(later, trade_no="T-later", now=NOW.replace(hour=5))
    monkeypatch.setattr("lottery_luck.api.DeepSeekFlashProvider", _QuietProvider)

    response = _predict(paying)

    assert response.status_code == 200, response.text
    assert response.json()["payment_order_no"] == later
    assert _status(repo, first) == "paid"
    assert _status(repo, later) == "used"


def test_failures_unrelated_to_the_model_do_not_use_retry_slots(paying, repo, monkeypatch):
    order_no = "LLnonai0000000000000000001"
    _paid_order(repo, order_no)
    original = PredictionEngine.predict

    def broken(*args, **kwargs):
        raise ValueError("bad input")

    monkeypatch.setattr(PredictionEngine, "predict", broken)
    for _ in range(4):
        assert _predict(paying).status_code == 400
    monkeypatch.setattr(PredictionEngine, "predict", original)

    response = _predict(paying)

    assert response.status_code == 200, response.text
    assert _status(repo, order_no) == "used"


def test_preview_without_payment_does_not_construct_the_model(monkeypatch):
    monkeypatch.setenv("VERCEL_ENV", "preview")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "preview-should-not-be-used")
    monkeypatch.delenv("LOTTERY_LUCK_PAYMENT_ENABLED", raising=False)

    class BoomProvider:
        def __init__(self, *, api_key, strict_errors):
            raise AssertionError("preview must not construct the model client")

        def close(self):
            pass

    monkeypatch.setattr("lottery_luck.api.DeepSeekFlashProvider", BoomProvider)
    response = TestClient(app).post("/api/predict", json=PREDICT_BODY)

    assert response.status_code == 200
    assert response.json()["personal_basis"]["ai_enabled"] is False


def test_predict_limits_follow_payment_and_vercel_env(monkeypatch):
    from lottery_luck.predict_guard import model_calls_allowed, predict_rate_limit_applies

    monkeypatch.delenv("VERCEL_ENV", raising=False)
    monkeypatch.delenv("LOTTERY_LUCK_PAYMENT_ENABLED", raising=False)
    assert predict_rate_limit_applies() is False
    assert model_calls_allowed() is True

    monkeypatch.setenv("VERCEL_ENV", "preview")
    assert predict_rate_limit_applies() is True
    assert model_calls_allowed() is False

    monkeypatch.setenv("LOTTERY_LUCK_PAYMENT_ENABLED", "true")
    assert model_calls_allowed() is True

    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.delenv("LOTTERY_LUCK_PAYMENT_ENABLED", raising=False)
    assert predict_rate_limit_applies() is True
    assert model_calls_allowed() is True


def test_unexpected_error_returns_the_credit(paying, repo, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("lottery_luck.api.PredictionEngine.predict", broken)
    _paid_order(repo, "LLboom0000000000000000001")

    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/predict", json=PREDICT_BODY, headers={"X-Lottery-Client-Id": CLIENT}
    )

    assert response.status_code == 500
    assert _status(repo, "LLboom0000000000000000001") == "paid"


def test_concurrent_claims_never_reuse_one_order(repo):
    _paid_order(repo, "LLrace0000000000000000001")
    results: list[str | None] = []
    barrier = threading.Barrier(8)

    def claim():
        barrier.wait()
        results.append(LotteryRepository(repo.db_path).claim_prediction_credit(CLIENT))

    threads = [threading.Thread(target=claim) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert [r for r in results if r] == ["LLrace0000000000000000001"]
    assert results.count(None) == 7


def test_claim_skips_order_taken_between_select_and_update(repo, monkeypatch):
    _paid_order(repo, "LLskip0000000000000000001")
    _paid_order(repo, "LLskip0000000000000000002")
    original = payment_store._oldest_paid_order_no
    stolen = []

    def racing_select(connection, client_id, exclude=frozenset()):
        order_no = original(connection, client_id, exclude)
        if not stolen:
            # 另一个请求在本请求 SELECT 之后、UPDATE 之前抢走了这一笔。
            stolen.append(order_no)
            connection.execute(
                "UPDATE payment_orders SET status = 'used' WHERE order_no = ?", (order_no,)
            )
            connection.commit()
        return order_no

    monkeypatch.setattr(payment_store, "_oldest_paid_order_no", racing_select)

    claimed = repo.claim_prediction_credit(CLIENT)

    assert claimed is not None and claimed != stolen[0]


def test_release_only_returns_used_orders(repo):
    _paid_order(repo, "LLrelease00000000000000001")
    assert not repo.release_prediction_credit("LLrelease00000000000000001")
    assert repo.claim_prediction_credit(CLIENT) == "LLrelease00000000000000001"
    assert repo.release_prediction_credit("LLrelease00000000000000001")
    assert _status(repo, "LLrelease00000000000000001") == "paid"
    assert repo.get_payment_order("LLrelease00000000000000001")["used_at"] is None


def test_predict_behaves_as_before_when_payment_disabled(monkeypatch, repo):
    monkeypatch.delenv("LOTTERY_LUCK_PAYMENT_ENABLED", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    app.dependency_overrides[get_repository] = lambda: repo
    try:
        response = TestClient(app).post("/api/predict", json=PREDICT_BODY)
    finally:
        app.dependency_overrides.pop(get_repository, None)
    assert response.status_code == 200
    assert response.json()["numbers"]["main"]
