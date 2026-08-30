import pytest
from fastapi.testclient import TestClient

from lottery_luck import http_cache
from lottery_luck.api import app


client = TestClient(app)

PUBLIC_ROUTES = (
    "/api/games",
    "/api/analysis/ssq?window=30",
    "/api/calendar",
)


def test_public_cache_value_combines_shared_max_age_and_stale_window():
    assert http_cache.public_cache_value(max_age=300, stale_while_revalidate=600) == (
        "public, max-age=0, s-maxage=300, stale-while-revalidate=600"
    )


def test_public_cache_value_falls_back_to_no_store_when_ttl_disabled():
    assert http_cache.public_cache_value(max_age=0, stale_while_revalidate=600) == (
        "no-store"
    )


def test_public_cache_ttl_reads_environment_override(monkeypatch):
    monkeypatch.setenv("LOTTERY_LUCK_PUBLIC_CACHE_SECONDS", "42")
    monkeypatch.setenv("LOTTERY_LUCK_PUBLIC_CACHE_STALE_SECONDS", "84")

    assert http_cache.public_cache_seconds() == 42
    assert http_cache.public_cache_stale_seconds() == 84


@pytest.mark.parametrize(
    "raw", ["", "  ", "abc", "-1", "1.5"], ids=["empty", "blank", "text", "negative", "float"]
)
def test_public_cache_ttl_ignores_invalid_environment_values(monkeypatch, raw):
    monkeypatch.setenv("LOTTERY_LUCK_PUBLIC_CACHE_SECONDS", raw)

    assert http_cache.public_cache_seconds() == http_cache.DEFAULT_PUBLIC_CACHE_SECONDS


@pytest.mark.parametrize("route", PUBLIC_ROUTES)
def test_public_read_routes_are_cdn_cacheable(route):
    response = client.get(route)

    assert response.status_code == 200
    assert response.headers["cache-control"] == http_cache.public_cache_value()


def test_health_route_stays_uncached():
    response = client.get("/api/health")

    assert response.status_code == 200
    assert "s-maxage" not in response.headers.get("cache-control", "")


def test_public_cache_headers_follow_environment_override(monkeypatch):
    monkeypatch.setenv("LOTTERY_LUCK_PUBLIC_CACHE_SECONDS", "77")
    monkeypatch.setenv("LOTTERY_LUCK_PUBLIC_CACHE_STALE_SECONDS", "88")

    response = client.get("/api/games")

    assert response.headers["cache-control"] == (
        "public, max-age=0, s-maxage=77, stale-while-revalidate=88"
    )


def test_unsupported_game_error_is_not_cdn_cached():
    response = client.get("/api/analysis/not-a-game")

    assert response.status_code == 404
    assert "s-maxage" not in response.headers.get("cache-control", "")


def test_public_cache_states_a_private_lifetime_of_zero():
    """Browsers ignore `s-maxage`; without `max-age` they guess.

    This pins the declared private lifetime only. It is deliberately not
    asserting that browsers never cache: `stale-while-revalidate` is not
    shared-scoped, so a browser implementing it may still serve a stale body.
    """
    value = http_cache.public_cache_value()

    assert "max-age=0" in value
    assert value.index("max-age=0") < value.index("s-maxage")
