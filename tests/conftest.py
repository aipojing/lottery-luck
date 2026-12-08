import pytest

from lottery_luck import database

# config.load_local_env() 会把本机 .env 读进进程环境。AI 改为服务端密钥后，
# 测试若继承这些值就会真实调用 DeepSeek 或启用收费；逐个测试清掉，需要的测试再显式设置。
_ISOLATED_ENV_NAMES = (
    "DEEPSEEK_API_KEY",
    "LOTTERY_LUCK_PAYMENT_ENABLED",
    "LOTTERY_LUCK_PAYMENT_NOTIFY_BASE_URL",
    "LOTTERY_LUCK_PAYMENT_RETURN_URL",
    "LOTTERY_LUCK_PREDICT_PRICE_CENTS",
    "ALIPAY_APP_ID",
    "ALIPAY_PRIVATE_KEY",
    "ALIPAY_PUBLIC_KEY",
    "ALIPAY_GATEWAY_URL",
    "ALIPAY_SELLER_ID",
)


@pytest.fixture(autouse=True)
def isolate_secret_environment(monkeypatch):
    """Never let tests reach DeepSeek or Alipay with real local credentials."""
    for name in _ISOLATED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def reset_database_connection_cache():
    """Keep the per-thread remote connection cache from leaking across tests."""
    database.reset_connection_cache()
    yield
    database.reset_connection_cache()
