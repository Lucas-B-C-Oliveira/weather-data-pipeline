"""Persistence: the port the application depends on and its PostgreSQL implementation."""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any, LiteralString, Protocol
from uuid import UUID

from psycopg import Connection
from psycopg import Error as DatabaseError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from weather.errors import DatabaseUnavailableError
from weather.models import (
    City,
    CityFailure,
    CityResolution,
    CollectionRun,
    Page,
    WeatherReading,
)


class WeatherRepository(Protocol):
    def save_run(
        self,
        run: CollectionRun,
        readings: Sequence[WeatherReading],
        supersedes: Mapping[str, str] | None = None,
    ) -> None:
        """Store the run and its readings. `supersedes` (GeoNames id -> legacy id) moves a
        legacy city's history to the id it is now known by."""
        ...

    def get_run(self, run_id: UUID) -> CollectionRun | None: ...

    def list_runs(self, *, limit: int, offset: int) -> Page[CollectionRun]: ...

    def latest_readings(
        self, cities: Sequence[str] = (), city_ids: Sequence[str] = ()
    ) -> list[WeatherReading]:
        """The most recent reading of each city, or only of the cities with these names (any case)
        or ids. Namesakes are different cities, each with its own reading."""
        ...

    def list_readings(
        self,
        *,
        cities: Sequence[str] = (),
        city_ids: Sequence[str] = (),
        limit: int,
        offset: int,
    ) -> Page[WeatherReading]:
        """Every stored reading, newest first, or only those of the cities with these names (any
        case) or ids."""
        ...

    def known_cities(self) -> list[City]:
        """Every city collected before, with its latest coordinates."""
        ...

    def ping(self) -> None:
        """Raise `DatabaseUnavailableError` if the database cannot be reached."""
        ...


_INSERT_RUN = """
INSERT INTO collection_runs
    (id, requested_cities, readings_collected, failures, resolutions, started_at, finished_at)
VALUES (%(id)s, %(requested_cities)s, %(readings_collected)s, %(failures)s, %(resolutions)s,
        %(started_at)s, %(finished_at)s)
"""

# A city's name, place and coordinates are those of its latest collection.
_UPSERT_CITY = """
INSERT INTO cities (id, name, country_code, country, region, latitude, longitude)
VALUES (%(id)s, %(name)s, %(country_code)s, %(country)s, %(region)s, %(latitude)s, %(longitude)s)
ON CONFLICT (id) DO UPDATE SET
    name         = excluded.name,
    country_code = excluded.country_code,
    country      = excluded.country,
    region       = excluded.region,
    latitude     = excluded.latitude,
    longitude    = excluded.longitude
"""

_MOVE_READINGS = "UPDATE weather_readings SET city_id = %(new)s WHERE city_id = %(old)s"
_DELETE_CITY = "DELETE FROM cities WHERE id = %(id)s"

_UPSERT_READING = """
INSERT INTO weather_readings
    (city_id, observed_at, temperature_c, humidity_percent, wind_speed_mps, issues, run_id)
VALUES (%(city_id)s, %(observed_at)s, %(temperature_c)s, %(humidity_percent)s,
        %(wind_speed_mps)s, %(issues)s, %(run_id)s)
ON CONFLICT (city_id, observed_at) DO UPDATE SET
    temperature_c    = excluded.temperature_c,
    humidity_percent = excluded.humidity_percent,
    wind_speed_mps   = excluded.wind_speed_mps,
    issues           = excluded.issues,
    run_id           = excluded.run_id
"""

_SELECT_RUN = """
SELECT id, requested_cities, readings_collected, failures, resolutions, started_at, finished_at
FROM collection_runs
WHERE id = %(id)s
"""

_SELECT_RUNS_PAGE = """
SELECT id, requested_cities, readings_collected, failures, resolutions, started_at, finished_at
FROM collection_runs
ORDER BY started_at DESC, id DESC
LIMIT %(limit)s OFFSET %(offset)s
"""

_COUNT_RUNS = "SELECT COUNT(*) AS total FROM collection_runs"

# The reading queries filter alike: no filter, or the cities with one of these lowercased names
# (served by the index on `lower(name)`) or ids. DISTINCT ON keeps the first row of each city; the
# index on `(city_id, observed_at DESC)` (migration 0005) serves the ordering.
_SELECT_LATEST_READINGS = """
SELECT * FROM (
SELECT DISTINCT ON (r.city_id)
    c.id AS city_id, c.name, c.country_code, c.country, c.region, c.latitude, c.longitude,
    r.observed_at, r.temperature_c, r.humidity_percent, r.wind_speed_mps, r.issues
FROM weather_readings r JOIN cities c ON c.id = r.city_id
WHERE
    (cardinality(%(names)s::text[]) = 0 AND cardinality(%(ids)s::text[]) = 0)
    OR lower(c.name) = ANY(%(names)s) OR c.id = ANY(%(ids)s)
ORDER BY r.city_id, r.observed_at DESC
) latest
ORDER BY name, city_id
"""

_SELECT_READINGS_PAGE = """
SELECT
    c.id AS city_id, c.name, c.country_code, c.country, c.region, c.latitude, c.longitude,
    r.observed_at, r.temperature_c, r.humidity_percent, r.wind_speed_mps, r.issues
FROM weather_readings r JOIN cities c ON c.id = r.city_id
WHERE
    (cardinality(%(names)s::text[]) = 0 AND cardinality(%(ids)s::text[]) = 0)
    OR lower(c.name) = ANY(%(names)s) OR c.id = ANY(%(ids)s)
ORDER BY r.observed_at DESC, c.name, c.id
LIMIT %(limit)s OFFSET %(offset)s
"""

_COUNT_READINGS = """
SELECT COUNT(*) AS total
FROM weather_readings r JOIN cities c ON c.id = r.city_id
WHERE
    (cardinality(%(names)s::text[]) = 0 AND cardinality(%(ids)s::text[]) = 0)
    OR lower(c.name) = ANY(%(names)s) OR c.id = ANY(%(ids)s)
"""

_SELECT_KNOWN_CITIES = """
SELECT id AS city_id, name, country_code, country, region, latitude, longitude
FROM cities
ORDER BY name, id
"""

type DictConnection = Connection[dict[str, Any]]


class PostgresWeatherRepository:
    def __init__(self, pool: ConnectionPool[DictConnection]) -> None:
        self._pool = pool

    def save_run(
        self,
        run: CollectionRun,
        readings: Sequence[WeatherReading],
        supersedes: Mapping[str, str] | None = None,
    ) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                _INSERT_RUN,
                {
                    "id": run.id,
                    "requested_cities": run.requested_cities,
                    "readings_collected": run.readings_collected,
                    "failures": Jsonb([asdict(failure) for failure in run.failures]),
                    "resolutions": Jsonb([asdict(r) for r in run.resolutions]),
                    "started_at": run.started_at,
                    "finished_at": run.finished_at,
                },
            )
            cities = {reading.city.id: reading.city for reading in readings}
            cursor.executemany(_UPSERT_CITY, [asdict(city) for city in cities.values()])
            for new, old in (supersedes or {}).items():
                cursor.execute(_MOVE_READINGS, {"new": new, "old": old})
                cursor.execute(_DELETE_CITY, {"id": old})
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

    def latest_readings(
        self, cities: Sequence[str] = (), city_ids: Sequence[str] = ()
    ) -> list[WeatherReading]:
        with self._connect() as connection:
            params = _city_filter(cities, city_ids)
            rows = connection.execute(_SELECT_LATEST_READINGS, params).fetchall()
        return [_reading_from_row(row) for row in rows]

    def list_readings(
        self,
        *,
        cities: Sequence[str] = (),
        city_ids: Sequence[str] = (),
        limit: int,
        offset: int,
    ) -> Page[WeatherReading]:
        with self._connect() as connection:
            params = {**_city_filter(cities, city_ids), "limit": limit, "offset": offset}
            rows = connection.execute(_SELECT_READINGS_PAGE, params).fetchall()
            total = _count(connection, _COUNT_READINGS, params)
        return Page([_reading_from_row(row) for row in rows], total)

    def known_cities(self) -> list[City]:
        with self._connect() as connection:
            rows = connection.execute(_SELECT_KNOWN_CITIES).fetchall()
        return [_city_from_row(row) for row in rows]

    def ping(self) -> None:
        try:
            with self._connect() as connection:
                connection.execute("SELECT 1")
        except DatabaseError as error:
            raise DatabaseUnavailableError(str(error)) from error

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
        # Timestamps come back in UTC whatever the server's time zone, as the API documents them.
        kwargs={"row_factory": dict_row, "options": "-c TimeZone=UTC"},
        open=False,
    )


def _city_filter(names: Sequence[str], ids: Sequence[str]) -> dict[str, list[str]]:
    """Names ignore case; the index on `lower(name)` serves them."""
    return {"names": [name.strip().lower() for name in names], "ids": list(ids)}


def _reading_params(reading: WeatherReading, run_id: UUID) -> dict[str, Any]:
    return {
        "city_id": reading.city.id,
        "observed_at": reading.observed_at,
        "temperature_c": reading.temperature_c,
        "humidity_percent": reading.humidity_percent,
        "wind_speed_mps": reading.wind_speed_mps,
        "issues": Jsonb(list(reading.issues)),
        "run_id": run_id,
    }


def _city_from_row(row: dict[str, Any]) -> City:
    return City(
        id=row["city_id"],
        name=row["name"],
        latitude=row["latitude"],
        longitude=row["longitude"],
        country_code=row["country_code"],
        country=row["country"],
        region=row["region"],
    )


def _reading_from_row(row: dict[str, Any]) -> WeatherReading:
    return WeatherReading(
        city=_city_from_row(row),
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
        resolutions=[_resolution_from_json(r) for r in row["resolutions"]],
    )


def _resolution_from_json(resolution: dict[str, Any]) -> CityResolution:
    return CityResolution(
        query=resolution["query"],
        city=City(**resolution["city"]),
        alternatives=tuple(City(**city) for city in resolution["alternatives"]),
    )


def _count(connection: DictConnection, query: LiteralString, params: dict[str, Any]) -> int:
    row = connection.execute(query, params).fetchone()
    return int(row["total"]) if row else 0
