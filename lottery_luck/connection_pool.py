"""Per-thread reuse of expensive remote database connections.

Opening a libSQL connection costs a TLS handshake, an auth exchange and a
``PRAGMA`` round trip before the first row is read. Doing that for every query
dominated request latency, so connections are kept alive per thread and handed
back to each caller instead of being rebuilt.

A pooled handle stays usable across ``with`` blocks: settling a block commits or
rolls back the transaction but leaves the connection open.
"""

from __future__ import annotations

import threading
import time
import weakref
from typing import Any, Callable, Iterator

ConnectionFactory = Callable[[], Any]
Clock = Callable[[], float]

DEFAULT_MAX_IDLE_SECONDS = 60

READ_ONLY_PREFIXES = ("select", "pragma", "explain")
TRANSACTION_START_PREFIXES = ("begin", "savepoint")


def is_read_only(sql: str) -> bool:
    """Whether a statement is safe to replay on a fresh connection.

    Writes are never replayed: a statement that reached the server before the
    transport failed would be applied twice.
    """
    return sql.lstrip().lower().startswith(READ_ONLY_PREFIXES)


def opens_transaction(sql: str) -> bool:
    """Whether a statement starts an explicit transaction."""
    return sql.lstrip().lower().startswith(TRANSACTION_START_PREFIXES)


def _in_transaction(connection: Any) -> bool:
    """Conservative transaction probe — unknown state counts as "in one"."""
    try:
        return bool(connection.in_transaction)
    except Exception:  # pragma: no cover - driver specific
        return True


class PooledConnection:
    """A reusable connection handle whose ``with`` block does not close it."""

    def __init__(self, factory: ConnectionFactory):
        self._factory = factory
        self._connection: Any | None = factory()
        # Tracked here rather than asked of the driver: RemoteConnection reports
        # `in_transaction` as False when the underlying libSQL connection does
        # not expose it at all, which would make an explicit BEGIN look like
        # autocommit and let a failed read be replayed outside its transaction.
        self._explicit_transaction = False
        # Set by a successful write that has not been settled yet. Replaying a
        # read while one is pending would reconnect and lose the write.
        self._dirty = False
        # Set when a statement failed and we chose not to replay it. The
        # connection may be healthy (a rejected statement) or dead (a broken
        # stream), so it stays usable for the caller's rollback but is not
        # handed to the next caller until a settle proves it healthy.
        self._suspect = False

    @property
    def is_open(self) -> bool:
        return self._connection is not None

    @property
    def is_reusable(self) -> bool:
        return self._connection is not None and not self._suspect

    @property
    def in_transaction(self) -> bool:
        connection = self._connection
        return False if connection is None else _in_transaction(connection)

    def execute(self, sql: str, parameters: Any = ()) -> Any:
        return self._run("execute", sql, parameters, retryable=is_read_only(sql))

    def executemany(self, sql: str, parameters: Any) -> Any:
        return self._run("executemany", sql, parameters, retryable=False)

    def cursor(self) -> Any:
        return self._require().cursor()

    def commit(self) -> None:
        self._require().commit()
        self._settled()

    def rollback(self) -> None:
        self._require().rollback()
        self._settled()

    def _settled(self) -> None:
        """A completed commit/rollback also proves the connection is alive."""
        self._explicit_transaction = False
        self._dirty = False
        self._suspect = False

    def close(self) -> None:
        """No-op: the handle is pooled, use :meth:`dispose` to really close."""

    def dispose(self) -> None:
        """Close the underlying connection and mark the handle unusable."""
        connection, self._connection = self._connection, None
        self._explicit_transaction = False
        self._dirty = False
        self._suspect = False
        if connection is None:
            return
        try:
            connection.close()
        except Exception:  # pragma: no cover - driver specific
            pass

    def __enter__(self) -> "PooledConnection":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        connection = self._connection
        if connection is None:
            return
        try:
            if exc_type is None:
                self.commit()
            else:
                self.rollback()
        except Exception:
            self.dispose()
            if exc_type is None:
                raise

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        connection = self.__dict__.get("_connection")
        if connection is None:
            raise AttributeError(name)
        return getattr(connection, name)

    def _require(self) -> Any:
        connection = self._connection
        if connection is None:
            raise RuntimeError("pooled connection has been disposed")
        return connection

    def _run(self, method: str, sql: str, parameters: Any, *, retryable: bool) -> Any:
        connection = self._require()
        replayable = (
            retryable
            and not self._explicit_transaction
            and not self._dirty
            and not _in_transaction(connection)
        )
        try:
            return self._dispatch(connection, method, sql, parameters)
        except Exception:
            if not replayable:
                # A rejected statement leaves the connection healthy, and the
                # caller still needs it to roll back. Retire it later instead.
                self._suspect = True
                raise
            self.dispose()
        self._connection = self._factory()
        try:
            return self._dispatch(self._connection, method, sql, parameters)
        except Exception:
            self.dispose()
            raise

    def _dispatch(self, connection: Any, method: str, sql: str, parameters: Any) -> Any:
        result = getattr(connection, method)(sql, parameters)
        if opens_transaction(sql):
            self._explicit_transaction = True
        if not is_read_only(sql):
            self._dirty = True
        return result


class ConnectionPool:
    """Caches one :class:`PooledConnection` per thread, keyed by target.

    Serverless instances are frozen between invocations, so a connection that
    sat idle for a long time is likely dead on the other end. Rather than find
    out on the next query, anything idle past ``max_idle_seconds`` is rebuilt.

    The idle gap is measured on the wall clock, not ``time.monotonic``: a
    suspended microVM does not advance ``CLOCK_MONOTONIC``, so a monotonic
    clock would report roughly zero elapsed time across exactly the freeze this
    ceiling exists to catch.
    """

    def __init__(
        self,
        max_idle_seconds: float = DEFAULT_MAX_IDLE_SECONDS,
        clock: Clock = time.time,
    ) -> None:
        self._local = threading.local()
        self._lock = threading.Lock()
        # Weak: a worker thread can end while its handle is still registered,
        # and a strong list would keep that connection alive for the life of
        # the process. Only reachable handles need disposing.
        self._handles: weakref.WeakSet[PooledConnection] = weakref.WeakSet()
        self._max_idle_seconds = max_idle_seconds
        self._clock = clock

    def clock_source(self) -> Clock:
        """The clock used for idle accounting (diagnostics, tests)."""
        return self._clock

    def acquire(
        self,
        key: Any,
        factory: ConnectionFactory,
        max_idle_seconds: float | None = None,
    ) -> PooledConnection:
        now = self._clock()
        cached: PooledConnection | None = getattr(self._local, "handle", None)
        if cached is not None:
            reusable = (
                getattr(self._local, "key", None) == key
                and cached.is_reusable
                and not self._is_stale(now, max_idle_seconds)
            )
            if reusable:
                self._local.last_used = now
                return cached
            self._retire(cached)

        handle = PooledConnection(factory)
        self._local.handle = handle
        self._local.key = key
        self._local.last_used = now
        with self._lock:
            self._handles.add(handle)
        return handle

    def _is_stale(self, now: float, max_idle_seconds: float | None) -> bool:
        ceiling = (
            self._max_idle_seconds if max_idle_seconds is None else max_idle_seconds
        )
        if ceiling <= 0:
            return False
        last_used = getattr(self._local, "last_used", None)
        if last_used is None:
            return False
        return (now - last_used) > ceiling

    def tracked_handles(self) -> int:
        """How many pooled handles are still reachable (diagnostics, tests)."""
        with self._lock:
            return len(self._handles)

    def reset(self) -> None:
        """Dispose every pooled connection, on this thread and any other."""
        for handle in self._drain():
            handle.dispose()
        self._local.handle = None
        self._local.key = None
        self._local.last_used = None

    def _retire(self, handle: PooledConnection) -> None:
        handle.dispose()
        with self._lock:
            self._handles.discard(handle)
        self._local.handle = None
        self._local.key = None
        self._local.last_used = None

    def _drain(self) -> Iterator[PooledConnection]:
        with self._lock:
            handles = list(self._handles)
            self._handles.clear()
        return iter(handles)
