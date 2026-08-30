import gc
import sqlite3
import threading

import pytest

from lottery_luck import database
from lottery_luck.connection_pool import ConnectionPool

from test_database import FakeLibsqlConnection, FakeLibsqlCursor


class RecordingLibsql:
    """Stands in for the libSQL module and counts how often it dials out."""

    def __init__(self, connection_factory=FakeLibsqlConnection):
        self.connections = []
        self._connection_factory = connection_factory

    def connect(self, *, database, auth_token):
        connection = self._connection_factory()
        connection.url = database
        connection.auth_token = auth_token
        self.connections.append(connection)
        return connection


class FlakyLibsqlConnection(FakeLibsqlConnection):
    """Fails every statement until :attr:`healthy` is set."""

    healthy = True

    def __init__(self):
        super().__init__()
        self.healthy = type(self).healthy

    def execute(self, sql, parameters=()):
        if not self.healthy:
            raise sqlite3.OperationalError("stream closed")
        return super().execute(sql, parameters)

    def executemany(self, sql, parameters):
        if not self.healthy:
            raise sqlite3.OperationalError("stream closed")
        self.executed.append((sql, parameters))
        return FakeLibsqlCursor(rowcount=len(list(parameters)))


@pytest.fixture
def remote_env(monkeypatch):
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://lottery.turso.io")
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "secret-token")
    return monkeypatch


def _install(monkeypatch, libsql):
    monkeypatch.setattr(database, "_load_libsql", lambda: libsql)
    return libsql


def test_remote_connections_are_reused_across_calls_on_one_thread(remote_env):
    libsql = _install(remote_env, RecordingLibsql())

    first = database.connect_database()
    with first:
        first.execute("SELECT one").fetchall()
    second = database.connect_database()
    with second:
        second.execute("SELECT one").fetchall()

    assert len(libsql.connections) == 1


def test_reused_connection_issues_the_foreign_key_pragma_only_once(remote_env):
    libsql = _install(remote_env, RecordingLibsql())

    for _ in range(3):
        with database.connect_database() as connection:
            connection.execute("SELECT one").fetchall()

    raw = libsql.connections[0]
    pragmas = [sql for sql, _ in raw.executed if sql.startswith("PRAGMA")]
    assert pragmas == ["PRAGMA foreign_keys = ON"]


def test_context_manager_commits_without_closing_the_pooled_connection(remote_env):
    libsql = _install(remote_env, RecordingLibsql())

    with database.connect_database() as connection:
        connection.execute("INSERT row")

    raw = libsql.connections[0]
    assert raw.committed is True
    assert raw.closed is False


def test_context_manager_rolls_back_without_closing_the_pooled_connection(remote_env):
    libsql = _install(remote_env, RecordingLibsql())

    connection = database.connect_database()
    with pytest.raises(ValueError, match="boom"):
        with connection:
            connection.execute("INSERT row")
            raise ValueError("boom")

    raw = libsql.connections[0]
    assert raw.rolled_back is True
    assert raw.closed is False


def test_each_thread_gets_its_own_remote_connection(remote_env):
    libsql = _install(remote_env, RecordingLibsql())

    def use_connection():
        with database.connect_database() as connection:
            connection.execute("SELECT one").fetchall()

    use_connection()
    worker = threading.Thread(target=use_connection)
    worker.start()
    worker.join()

    assert len(libsql.connections) == 2


def test_changing_the_database_url_invalidates_the_cached_connection(remote_env):
    libsql = _install(remote_env, RecordingLibsql())

    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()
    remote_env.setenv("TURSO_DATABASE_URL", "libsql://other.turso.io")
    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()

    assert [raw.url for raw in libsql.connections] == [
        "libsql://lottery.turso.io",
        "libsql://other.turso.io",
    ]
    assert libsql.connections[0].closed is True


def test_stale_read_reconnects_and_retries_once(remote_env):
    libsql = _install(remote_env, RecordingLibsql(FlakyLibsqlConnection))

    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()

    libsql.connections[0].healthy = False

    with database.connect_database() as connection:
        rows = connection.execute("SELECT one").fetchall()

    assert len(libsql.connections) == 2
    assert [row["game_key"] for row in rows] == ["game-a", "game-b"]


def test_failed_write_is_not_retried_but_drops_the_cached_connection(remote_env):
    libsql = _install(remote_env, RecordingLibsql(FlakyLibsqlConnection))

    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()
    libsql.connections[0].healthy = False

    with pytest.raises(sqlite3.OperationalError, match="stream closed"):
        with database.connect_database() as connection:
            connection.execute("INSERT row")

    assert len(libsql.connections) == 1

    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()
    assert len(libsql.connections) == 2


def test_executemany_is_never_retried(remote_env):
    libsql = _install(remote_env, RecordingLibsql(FlakyLibsqlConnection))

    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()
    libsql.connections[0].healthy = False

    with pytest.raises(sqlite3.OperationalError):
        with database.connect_database() as connection:
            connection.executemany("INSERT row", [()])

    assert len(libsql.connections) == 1


def test_reset_connection_cache_closes_pooled_connections(remote_env):
    libsql = _install(remote_env, RecordingLibsql())

    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()
    database.reset_connection_cache()

    assert libsql.connections[0].closed is True

    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()
    assert len(libsql.connections) == 2


def test_reuse_can_be_disabled_by_environment(remote_env):
    libsql = _install(remote_env, RecordingLibsql())
    remote_env.setenv("LOTTERY_LUCK_DB_CONNECTION_REUSE", "false")

    for _ in range(2):
        with database.connect_database() as connection:
            connection.execute("SELECT one").fetchall()

    assert len(libsql.connections) == 2
    assert all(raw.closed for raw in libsql.connections)


def test_pooled_connection_exposes_the_sqlite_row_api(remote_env):
    _install(remote_env, RecordingLibsql())

    with database.connect_database() as connection:
        assert connection.row_factory is sqlite3.Row
        cursor = connection.execute("SELECT one")
        first = cursor.fetchone()
        assert dict(first) == {"game_key": "game-a", "draw_count": 3}
        assert connection.execute("INSERT row").lastrowid == 42
        assert connection.in_transaction is True


def test_explicit_sqlite_path_is_never_pooled(tmp_path, remote_env):
    _install(remote_env, RecordingLibsql())

    first = database.connect_database(tmp_path / "local.sqlite")
    second = database.connect_database(tmp_path / "local.sqlite")
    try:
        assert isinstance(first, sqlite3.Connection)
        assert first is not second
    finally:
        first.close()
        second.close()


def test_fake_cursor_helper_stays_importable():
    cursor = FakeLibsqlCursor(rows=[("a",)], description=(("value",),))
    assert cursor.fetchone() == ("a",)


class FakeClock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def test_pool_rebuilds_a_connection_that_sat_idle_too_long():
    clock = FakeClock()
    built = []

    def factory():
        connection = FakeLibsqlConnection()
        built.append(connection)
        return connection

    pool = ConnectionPool(max_idle_seconds=60, clock=clock)

    pool.acquire("key", factory)
    clock.advance(61)
    pool.acquire("key", factory)

    assert len(built) == 2
    assert built[0].closed is True


def test_pool_keeps_a_connection_used_within_the_idle_window():
    clock = FakeClock()
    built = []

    def factory():
        connection = FakeLibsqlConnection()
        built.append(connection)
        return connection

    pool = ConnectionPool(max_idle_seconds=60, clock=clock)

    for _ in range(3):
        pool.acquire("key", factory)
        clock.advance(59)

    assert len(built) == 1


def test_zero_max_idle_disables_the_idle_check():
    clock = FakeClock()
    built = []

    def factory():
        connection = FakeLibsqlConnection()
        built.append(connection)
        return connection

    pool = ConnectionPool(max_idle_seconds=0, clock=clock)

    pool.acquire("key", factory)
    clock.advance(10_000)
    pool.acquire("key", factory)

    assert len(built) == 1


def test_connect_database_applies_the_configured_idle_ceiling(remote_env, monkeypatch):
    libsql = _install(remote_env, RecordingLibsql())
    remote_env.setenv("LOTTERY_LUCK_DB_CONNECTION_MAX_IDLE_SECONDS", "30")
    clock = FakeClock()
    monkeypatch.setattr(database._REMOTE_POOL, "_clock", clock)

    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()
    clock.advance(31)
    with database.connect_database() as connection:
        connection.execute("SELECT one").fetchall()

    assert len(libsql.connections) == 2


def test_connection_max_idle_seconds_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("LOTTERY_LUCK_DB_CONNECTION_MAX_IDLE_SECONDS", "not-a-number")

    assert database.connection_max_idle_seconds() == database.DEFAULT_CONNECTION_MAX_IDLE_SECONDS


def test_disposed_handle_refuses_further_statements():
    handle = ConnectionPool().acquire("key", FakeLibsqlConnection)
    handle.dispose()

    with pytest.raises(RuntimeError, match="disposed"):
        handle.execute("SELECT one")


def test_commit_failure_on_clean_exit_surfaces_and_disposes():
    class UncommittableConnection(FakeLibsqlConnection):
        def commit(self):
            raise sqlite3.OperationalError("stream closed")

    raw = UncommittableConnection()
    handle = ConnectionPool().acquire("key", lambda: raw)

    with pytest.raises(sqlite3.OperationalError, match="stream closed"):
        with handle:
            handle.execute("INSERT row")

    assert handle.is_open is False


def test_rollback_failure_does_not_mask_the_original_error():
    class UnrollbackableConnection(FakeLibsqlConnection):
        def rollback(self):
            raise sqlite3.OperationalError("stream closed")

    handle = ConnectionPool().acquire("key", UnrollbackableConnection)

    with pytest.raises(ValueError, match="boom"):
        with handle:
            raise ValueError("boom")

    assert handle.is_open is False


def test_retry_that_fails_again_disposes_the_handle():
    def dead_connection():
        connection = FlakyLibsqlConnection()
        connection.healthy = False
        return connection

    handle = ConnectionPool().acquire("key", dead_connection)

    with pytest.raises(sqlite3.OperationalError, match="stream closed"):
        handle.execute("SELECT one")

    assert handle.is_open is False


def test_pooled_handle_delegates_unknown_attributes():
    handle = ConnectionPool().acquire("key", FakeLibsqlConnection)

    assert handle.in_transaction is False
    with pytest.raises(AttributeError):
        handle.does_not_exist


class TransactionBlindConnection(FakeLibsqlConnection):
    """Reports no open transaction even after BEGIN.

    This is what RemoteConnection yields when the libSQL driver does not expose
    ``in_transaction`` at all, because it reads the attribute with a False
    default. The pool must not treat that as "safe to replay".
    """

    def __init__(self):
        super().__init__()
        self.healthy = True

    @property
    def in_transaction(self):
        return False

    def execute(self, sql, parameters=()):
        if not self.healthy:
            raise sqlite3.OperationalError("stream closed")
        self.executed.append((sql, parameters))
        return FakeLibsqlCursor(
            rows=[("game-a", 3)], description=(("game_key",), ("draw_count",))
        )


def _blind_pool():
    built = []

    def factory():
        connection = TransactionBlindConnection()
        built.append(connection)
        return connection

    return ConnectionPool().acquire("key", factory), built


def test_read_inside_an_explicit_transaction_is_never_replayed():
    handle, built = _blind_pool()
    handle.execute("BEGIN IMMEDIATE")
    built[0].healthy = False

    with pytest.raises(sqlite3.OperationalError, match="stream closed"):
        handle.execute("SELECT one")

    assert len(built) == 1, "replaying a read would silently drop the transaction"


def test_replay_resumes_after_the_transaction_commits():
    handle, built = _blind_pool()
    handle.execute("BEGIN IMMEDIATE")
    handle.commit()
    built[0].healthy = False

    handle.execute("SELECT one")

    assert len(built) == 2


def test_replay_resumes_after_the_transaction_rolls_back():
    handle, built = _blind_pool()
    handle.execute("BEGIN IMMEDIATE")
    handle.rollback()
    built[0].healthy = False

    handle.execute("SELECT one")

    assert len(built) == 2


def test_savepoint_also_blocks_replay():
    handle, built = _blind_pool()
    handle.execute("SAVEPOINT plan_write")
    built[0].healthy = False

    with pytest.raises(sqlite3.OperationalError):
        handle.execute("SELECT one")

    assert len(built) == 1


def test_pool_does_not_retain_handles_from_dead_threads():
    pool = ConnectionPool()
    built = []

    def factory():
        connection = FakeLibsqlConnection()
        built.append(connection)
        return connection

    def use_connection():
        pool.acquire("key", factory)

    for _ in range(5):
        worker = threading.Thread(target=use_connection)
        worker.start()
        worker.join()

    gc.collect()
    assert len(built) == 5
    assert pool.tracked_handles() == 0, (
        "handles from finished threads must not be retained by the pool"
    )


def test_pool_still_tracks_the_live_handle_on_this_thread():
    pool = ConnectionPool()
    handle = pool.acquire("key", FakeLibsqlConnection)

    assert pool.tracked_handles() == 1
    pool.reset()
    assert handle.is_open is False
    assert pool.tracked_handles() == 0


class SqlErrorConnection(FakeLibsqlConnection):
    """Healthy connection that rejects one specific statement, like a UNIQUE hit."""

    def execute(self, sql, parameters=()):
        if sql == "INSERT dup":
            raise sqlite3.IntegrityError("UNIQUE constraint failed")
        return super().execute(sql, parameters)


def test_sql_error_keeps_the_connection_usable_for_rollback():
    """A rejected statement means the SQL was bad, not that the socket died.

    crawler.py holds one connection across its whole game loop and calls
    rollback() inside its per-game except handler; disposing here aborted the
    entire daily crawl.
    """
    built = []

    def factory():
        connection = SqlErrorConnection()
        built.append(connection)
        return connection

    handle = ConnectionPool().acquire("key", factory)

    with pytest.raises(sqlite3.IntegrityError):
        handle.execute("INSERT dup")

    handle.rollback()
    handle.execute("SELECT one").fetchall()
    assert len(built) == 1
    assert built[0].closed is False


def test_crawler_shaped_loop_survives_a_failing_game():
    """Mirrors crawler.crawl_cwl_games: one connection, per-game try/except."""
    handle = ConnectionPool().acquire("key", SqlErrorConnection)
    handled = []

    with handle:
        for statement in ("INSERT dup", "INSERT row"):
            try:
                handle.execute(statement)
            except Exception as exc:
                handle.rollback()
                handled.append(type(exc).__name__)
            handle.execute("SELECT one").fetchall()

    assert handled == ["IntegrityError"]


def test_write_then_read_is_not_replayed_before_commit():
    """quota.py INSERTs then SELECTs without an explicit BEGIN.

    Replaying that SELECT on a fresh connection would throw away the pending
    INSERT and return None.
    """
    built = []

    def factory():
        connection = TransactionBlindConnection()
        built.append(connection)
        return connection

    handle = ConnectionPool().acquire("key", factory)
    handle.execute("INSERT INTO quota_accounts VALUES (?)", ("client",))
    built[0].healthy = False

    with pytest.raises(sqlite3.OperationalError):
        handle.execute("SELECT one")

    assert len(built) == 1, "an uncommitted write must block read replay"


def test_replay_resumes_after_the_pending_write_commits():
    built = []

    def factory():
        connection = TransactionBlindConnection()
        built.append(connection)
        return connection

    handle = ConnectionPool().acquire("key", factory)
    handle.execute("INSERT INTO quota_accounts VALUES (?)", ("client",))
    handle.commit()
    built[0].healthy = False

    handle.execute("SELECT one")

    assert len(built) == 2


def test_idle_ceiling_uses_a_clock_that_advances_while_suspended():
    """time.monotonic freezes with the microVM, defeating the staleness check."""
    import time as time_module

    from lottery_luck.connection_pool import ConnectionPool as Pool

    assert Pool().clock_source() is not time_module.monotonic
