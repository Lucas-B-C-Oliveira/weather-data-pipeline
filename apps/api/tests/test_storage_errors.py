"""The repository speaks the project's errors: nothing above it depends on the database driver."""

from contextlib import contextmanager

import pytest
from psycopg import OperationalError

from weather.errors import DatabaseUnavailableError
from weather.storage.repository import PostgresWeatherRepository


class UnreachablePool:
    @contextmanager
    def connection(self):
        raise OperationalError("connection refused")
        yield


def test_an_unreachable_database_is_a_database_unavailable_error():
    repository = PostgresWeatherRepository(UnreachablePool())  # type: ignore[arg-type]

    with pytest.raises(DatabaseUnavailableError, match="connection refused"):
        repository.ping()
