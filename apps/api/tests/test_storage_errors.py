"""The repository speaks the project's errors: nothing above it depends on the database driver."""

from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid7

import pytest
from psycopg import OperationalError, ProgrammingError
from psycopg_pool import PoolTimeout

from weather.errors import DatabaseUnavailableError
from weather.models import CollectionRun
from weather.storage.repository import PostgresWeatherRepository


class FailingPool:
    """A pool that fails the way a database outage does: at checkout, or mid-query."""

    def __init__(self, *, on_connect: Exception | None = None, on_query: Exception | None = None):
        self._on_connect = on_connect
        self._on_query = on_query

    @contextmanager
    def connection(self):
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
