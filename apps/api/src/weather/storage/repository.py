"""Persistence: the port the application depends on and its PostgreSQL implementation."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any, LiteralString, Protocol
from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from weather.models import City, CityFailure, CollectionRun, Page, WeatherReading


class WeatherRepository(Protocol):
    def save_run(self, run: CollectionRun, readings: Sequence[WeatherReading]) -> None: ...

    def get_run(self, run_id: UUID) -> CollectionRun | None: ...

    def list_runs(self, *, limit: int, offset: int) -> Page[CollectionRun]: ...

    def latest_readings(self, cities: Sequence[str] = ()) -> list[WeatherReading]:
        """The most recent reading of each city, or only of the given cities (any case)."""
        ...

    def list_readings(
        self, *, cities: Sequence[str] = (), limit: int, offset: int
    ) -> Page[WeatherReading]:
        """Every stored reading, newest first, or only those of the given cities (any case)."""
        ...

    def known_cities(self) -> list[City]:
        """Every city collected before, with its latest coordinates."""
        ...

    def ping(self) -> None:
        """Raise if the database cannot be reached."""
        ...


_INSERT_RUN = """
INSERT INTO collection_runs
    (id, requested_cities, readings_collected, failures, started_at, finished_at)
VALUES (%(id)s, %(requested_cities)s, %(readings_collected)s, %(failures)s,
        %(started_at)s, %(finished_at)s)
"""

_UPSERT_READING = """
INSERT INTO weather_readings
    (city, observed_at, country_code, latitude, longitude,
     temperature_c, humidity_percent, wind_speed_mps, issues, run_id)
VALUES (%(city)s, %(observed_at)s, %(country_code)s, %(latitude)s, %(longitude)s,
        %(temperature_c)s, %(humidity_percent)s, %(wind_speed_mps)s, %(issues)s, %(run_id)s)
ON CONFLICT (city, observed_at) DO UPDATE SET
    country_code     = excluded.country_code,
    latitude         = excluded.latitude,
    longitude        = excluded.longitude,
    temperature_c    = excluded.temperature_c,
    humidity_percent = excluded.humidity_percent,
    wind_speed_mps   = excluded.wind_speed_mps,
    issues           = excluded.issues,
    run_id           = excluded.run_id
"""

_SELECT_RUN = """
SELECT id, requested_cities, readings_collected, failures, started_at, finished_at
FROM collection_runs
WHERE id = %(id)s
"""

_SELECT_RUNS_PAGE = """
SELECT id, requested_cities, readings_collected, failures, started_at, finished_at
FROM collection_runs
ORDER BY started_at DESC, id DESC
LIMIT %(limit)s OFFSET %(offset)s
"""

_COUNT_RUNS = "SELECT COUNT(*) AS total FROM collection_runs"

# DISTINCT ON keeps the first row of each city; the primary key index serves the ordering.
_SELECT_LATEST_READINGS = """
SELECT DISTINCT ON (city)
    city, observed_at, country_code, latitude, longitude,
    temperature_c, humidity_percent, wind_speed_mps, issues
FROM weather_readings
WHERE cardinality(%(cities)s::text[]) = 0 OR lower(city) = ANY(%(cities)s)
ORDER BY city, observed_at DESC
"""

_SELECT_READINGS_PAGE = """
SELECT city, observed_at, country_code, latitude, longitude,
       temperature_c, humidity_percent, wind_speed_mps, issues
FROM weather_readings
WHERE cardinality(%(cities)s::text[]) = 0 OR lower(city) = ANY(%(cities)s)
ORDER BY observed_at DESC, city
LIMIT %(limit)s OFFSET %(offset)s
"""

_COUNT_READINGS = """
SELECT COUNT(*) AS total
FROM weather_readings
WHERE cardinality(%(cities)s::text[]) = 0 OR lower(city) = ANY(%(cities)s)
"""

_SELECT_KNOWN_CITIES = """
SELECT DISTINCT ON (city) city, country_code, latitude, longitude
FROM weather_readings
ORDER BY city, observed_at DESC
"""

type DictConnection = Connection[dict[str, Any]]


class PostgresWeatherRepository:
    def __init__(self, pool: ConnectionPool[DictConnection]) -> None:
        self._pool = pool

    def save_run(self, run: CollectionRun, readings: Sequence[WeatherReading]) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                _INSERT_RUN,
                {
                    "id": run.id,
                    "requested_cities": run.requested_cities,
                    "readings_collected": run.readings_collected,
                    "failures": Jsonb([asdict(failure) for failure in run.failures]),
                    "started_at": run.started_at,
                    "finished_at": run.finished_at,
                },
            )
            cursor.executemany(
                _UPSERT_READING, [_reading_params(reading, run.id) for reading in readings]
            )

    def get_run(self, run_id: UUID) -> CollectionRun | None:
        with self._connect() as connection:
            row = connection.execute(_SELECT_RUN, {"id": run_id}).fetchone()
        return _run_from_row(row) if row else None

    def list_runs(self, *, limit: int, offset: int) -> Page[CollectionRun]:
        with self._connect() as connection:
            params = {"limit": limit, "offset": offset}
            rows = connection.execute(_SELECT_RUNS_PAGE, params).fetchall()
            total = _count(connection, _COUNT_RUNS, params)
        return Page([_run_from_row(row) for row in rows], total)

    def latest_readings(self, cities: Sequence[str] = ()) -> list[WeatherReading]:
        with self._connect() as connection:
            params = {"cities": _lowercase(cities)}
            rows = connection.execute(_SELECT_LATEST_READINGS, params).fetchall()
        return [_reading_from_row(row) for row in rows]

    def list_readings(
        self, *, cities: Sequence[str] = (), limit: int, offset: int
    ) -> Page[WeatherReading]:
        with self._connect() as connection:
            params = {"cities": _lowercase(cities), "limit": limit, "offset": offset}
            rows = connection.execute(_SELECT_READINGS_PAGE, params).fetchall()
            total = _count(connection, _COUNT_READINGS, params)
        return Page([_reading_from_row(row) for row in rows], total)

    def known_cities(self) -> list[City]:
        with self._connect() as connection:
            rows = connection.execute(_SELECT_KNOWN_CITIES).fetchall()
        return [
            City(row["city"], row["latitude"], row["longitude"], row["country_code"])
            for row in rows
        ]

    def ping(self) -> None:
        with self._connect() as connection:
            connection.execute("SELECT 1")

    @contextmanager
    def _connect(self) -> Iterator[DictConnection]:
        """A pooled connection in a transaction: commits on success, rolls back on error."""
        with self._pool.connection() as connection:
            yield connection


def create_pool(database_url: str) -> ConnectionPool[DictConnection]:
    """A connection pool whose rows come back as dicts. It opens when entered as a context."""
    return ConnectionPool(
        database_url,
        connection_class=Connection[dict[str, Any]],
        kwargs={"row_factory": dict_row},
        open=False,
    )


def _lowercase(cities: Sequence[str]) -> list[str]:
    """City filters ignore case; the index on `lower(city)` serves them."""
    return [city.strip().lower() for city in cities]


def _reading_params(reading: WeatherReading, run_id: UUID) -> dict[str, Any]:
    return {
        "city": reading.city.name,
        "observed_at": reading.observed_at,
        "country_code": reading.city.country_code,
        "latitude": reading.city.latitude,
        "longitude": reading.city.longitude,
        "temperature_c": reading.temperature_c,
        "humidity_percent": reading.humidity_percent,
        "wind_speed_mps": reading.wind_speed_mps,
        "issues": Jsonb(list(reading.issues)),
        "run_id": run_id,
    }


def _reading_from_row(row: dict[str, Any]) -> WeatherReading:
    return WeatherReading(
        city=City(row["city"], row["latitude"], row["longitude"], row["country_code"]),
        observed_at=row["observed_at"],
        temperature_c=row["temperature_c"],
        humidity_percent=row["humidity_percent"],
        wind_speed_mps=row["wind_speed_mps"],
        issues=tuple(row["issues"]),
    )


def _run_from_row(row: dict[str, Any]) -> CollectionRun:
    return CollectionRun(
        id=row["id"],
        requested_cities=row["requested_cities"],
        readings_collected=row["readings_collected"],
        failures=[CityFailure(**failure) for failure in row["failures"]],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
    )


def _count(connection: DictConnection, query: LiteralString, params: dict[str, Any]) -> int:
    row = connection.execute(query, params).fetchone()
    return int(row["total"]) if row else 0
