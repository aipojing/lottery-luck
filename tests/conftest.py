import pytest

from lottery_luck import database


@pytest.fixture(autouse=True)
def reset_database_connection_cache():
    """Keep the per-thread remote connection cache from leaking across tests."""
    database.reset_connection_cache()
    yield
    database.reset_connection_cache()
