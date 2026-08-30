"""Shared-cache headers for public read-only API routes.

Draw data changes at most once a day, but every request used to reach the
serverless function and the remote database. Marking the public read routes as
CDN-cacheable lets the edge answer repeat visitors without touching either.
"""

from __future__ import annotations

import os

from fastapi import Response

PUBLIC_CACHE_SECONDS_ENV = "LOTTERY_LUCK_PUBLIC_CACHE_SECONDS"
PUBLIC_CACHE_STALE_SECONDS_ENV = "LOTTERY_LUCK_PUBLIC_CACHE_STALE_SECONDS"
DEFAULT_PUBLIC_CACHE_SECONDS = 300
DEFAULT_PUBLIC_CACHE_STALE_SECONDS = 600
NO_STORE = "no-store"


def _positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    cleaned = raw.strip()
    if not cleaned.isdigit():
        return default
    return int(cleaned)


def public_cache_seconds() -> int:
    """Shared (CDN) freshness window for public read routes, in seconds."""
    return _positive_int_env(PUBLIC_CACHE_SECONDS_ENV, DEFAULT_PUBLIC_CACHE_SECONDS)


def public_cache_stale_seconds() -> int:
    """How long the edge may serve stale content while it revalidates."""
    return _positive_int_env(
        PUBLIC_CACHE_STALE_SECONDS_ENV, DEFAULT_PUBLIC_CACHE_STALE_SECONDS
    )


def public_cache_value(
    max_age: int | None = None,
    stale_while_revalidate: int | None = None,
) -> str:
    """Build the ``Cache-Control`` value for a public read route.

    A zero freshness window disables shared caching entirely, which gives
    operators a kill switch through the environment.
    """
    seconds = public_cache_seconds() if max_age is None else max_age
    if seconds <= 0:
        return NO_STORE
    stale = (
        public_cache_stale_seconds()
        if stale_while_revalidate is None
        else stale_while_revalidate
    )
    # `max-age=0` is not redundant: browsers ignore `s-maxage`, and without an
    # explicit lifetime or a validator they fall back to heuristic caching.
    # It does not make private caching impossible, though — RFC 5861
    # `stale-while-revalidate` is not shared-scoped, so a browser that
    # implements it (Chrome does; Firefox and Safari do not) may still serve a
    # body up to `stale` seconds old. That is within tolerance here because the
    # draw data behind these routes is refreshed once a day.
    return (
        f"public, max-age=0, s-maxage={seconds}, stale-while-revalidate={stale}"
    )


def public_cache(response: Response) -> None:
    """FastAPI dependency that marks a read-only route as CDN-cacheable."""
    response.headers["Cache-Control"] = public_cache_value()
