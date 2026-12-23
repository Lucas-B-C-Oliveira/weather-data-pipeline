"""The repository speaks the project's errors: nothing above it depends on the database driver."""

import time
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid7

import pytest
from fastapi.testclient import TestClient
from psycopg import OperationalError, ProgrammingError
from psycopg_pool import PoolTimeout

from weather.api.app import create_app
from weather.config import Settings
from weather.errors import DatabaseUnavailableError
from weather.models import CollectionRun
from weather.storage import cli as storage_cli
from weather.storage import repository as repository_module
from weather.storage.repository import MAX_CONNECTIONS, PostgresWeatherRepository, open_pool


class FailingPool:
    """A pool that fails the way a database outage does: at checkout, or mid-query."""

    def __init__(self, *, on_connect: Exception | None = None, on_query: Exception | None = None):
        self._on_connect = on_connect
        self._on_query = on_query

    @contextmanager
    def connection(self, timeout: float | None = None):
        if self._on_connect:
            raise self._on_connect
        yield FailingConnection(self._on_query)

    def check(self) -> None:
        """`ConnectionPool.check`: drops the dead connections it holds."""


class FailingConnection:
    def __init__(self, error: Exception | None) -> None:
        self._error = error
        # psycopg marks a connection the server dropped as broken.
        self.broken = isinstance(error, OperationalError)

    def execute(self, *args, **kwargs):
        raise self._error

    @contextmanager
    def cursor(self):
        yield self

    executemany = execute

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        if self.broken:
            raise OperationalError("the connection is lost")


NOW = datetime(2026, 12, 22, tzinfo=UTC)

EVERY_METHOD = {
    "save_run": lambda r: r.save_run(CollectionRun(uuid7(), [], 0, [], NOW, NOW), []),
    "get_run": lambda r: r.get_run(uuid7()),
    "list_runs": lambda r: r.list_runs(limit=1, offset=0),
    "latest_readings": lambda r: r.latest_readings(),
    "list_readings": lambda r: r.list_readings(limit=1, offset=0),
    "known_cities": lambda r: r.known_cities(),
    "ping": lambda r: r.ping(),
}


@pytest.mark.parametrize("call", EVERY_METHOD.values(), ids=EVERY_METHOD.keys())
@pytest.mark.parametrize(
    "pool",
    [
        pytest.param(FailingPool(on_connect=OperationalError("connection refused")), id="refused"),
        pytest.param(
            FailingPool(on_connect=PoolTimeout("no connection in 5 s")), id="pool-timeout"
        ),
        pytest.param(
            FailingPool(on_query=OperationalError("server closed the connection")), id="lost"
        ),
    ],
)
def test_every_method_reports_an_unreachable_database_as_unavailable(pool, call):
    with pytest.raises(DatabaseUnavailableError):
        call(PostgresWeatherRepository(pool))  # type: ignore[arg-type]


def test_any_other_database_error_is_a_bug_not_an_outage():
    pool = FailingPool(on_query=ProgrammingError("column does not exist"))

    with pytest.raises(ProgrammingError):
        PostgresWeatherRepository(pool).latest_readings()  # type: ignore[arg-type]


def test_an_unreachable_database_stops_the_start_saying_so(monkeypatch):
    monkeypatch.setattr(repository_module, "STARTUP_WAIT_SECONDS", 1)

    with (
        pytest.raises(DatabaseUnavailableError, match="Could not connect to the database in 1 s"),
        open_pool("postgresql://weather@127.0.0.1:1/none"),
    ):
        pass


def test_the_api_does_not_start_without_its_database(monkeypatch):
    monkeypatch.setattr(repository_module, "STARTUP_WAIT_SECONDS", 1)
    app = create_app(Settings(_env_file=None, database_url="postgresql://weather@127.0.0.1:1/none"))

    with pytest.raises(DatabaseUnavailableError), TestClient(app):
        pass


def test_the_database_commands_fail_in_one_line(monkeypatch, caplog):
    monkeypatch.setattr(repository_module, "STARTUP_WAIT_SECONDS", 1)
    monkeypatch.setattr(storage_cli, "upgrade_database", lambda url: None)
    monkeypatch.setenv("WEATHER_DATABASE_URL", "postgresql://weather@127.0.0.1:1/none")

    assert storage_cli.main(["setup"]) == 1
    assert "Could not connect to the database" in caplog.text


class SlowDeadPool:
    """Every connection takes the whole wait it is allowed to arrive, then is found dead (or,
    with `lose_commit`, dies at COMMIT): the worst a restarting database can do to a step."""

    def __init__(self, *, lose_commit: bool = False) -> None:
        self.lose_commit = lose_commit
        self.checkouts = 0

    @contextmanager
    def connection(self, timeout: float):
        self.checkouts += 1
        time.sleep(timeout)
        yield DeadConnection(self.lose_commit)


class DeadConnection(FailingConnection):
    def __init__(self, lose_commit: bool) -> None:
        super().__init__(None if lose_commit else OperationalError("server closed the connection"))
        self.lose_commit = lose_commit
        self.broken = not lose_commit

    def execute(self, *args, **kwargs):
        if self._error:
            raise self._error
        return self

    def executemany(self, *args, **kwargs):
        return self.execute()

    def fetchone(self):
        # Any row asked for: a transaction id, or the status of one still committing.
        return {"xid": "1", "status": "in progress"}

    def fileno(self) -> int:
        return -1

    def commit(self) -> None:
        if self.lose_commit:
            self.broken = True
            raise OperationalError("consuming input failed: server closed the connection")


@pytest.fixture
def short_steps(monkeypatch):
    """A step of 0.3 s for a connection plus 0.5 s for the transaction: 0.8 s in all."""
    monkeypatch.setattr(repository_module, "CONNECTION_WAIT_SECONDS", 0.3)
    monkeypatch.setattr(repository_module, "TRANSACTION_DEADLINE_SECONDS", 0.5)


@pytest.mark.usefixtures("short_steps")
def test_a_read_meeting_only_dead_connections_never_outlasts_its_step():
    pool = SlowDeadPool()
    started = time.monotonic()

    with pytest.raises(DatabaseUnavailableError):
        PostgresWeatherRepository(pool).known_cities()  # type: ignore[arg-type]

    assert time.monotonic() - started < 1.0  # the 0.8 s step, not 11 tries of 0.3 s each
    assert pool.checkouts < MAX_CONNECTIONS


@pytest.mark.usefixtures("short_steps")
def test_a_save_lost_at_commit_and_its_look_up_share_one_step():
    pool = SlowDeadPool(lose_commit=True)
    run = CollectionRun(uuid7(), [], 0, [], NOW, NOW)
    started = time.monotonic()

    with pytest.raises(DatabaseUnavailableError):
        PostgresWeatherRepository(pool).save_run(run, [])  # type: ignore[arg-type]

    assert time.monotonic() - started < 1.0  # the save and the look-up after it: 0.8 s
