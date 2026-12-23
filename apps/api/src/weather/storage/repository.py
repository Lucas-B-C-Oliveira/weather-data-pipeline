"""Persistence: the port the application depends on and its PostgreSQL implementation."""

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any, LiteralString, Protocol
from uuid import UUID

from psycopg import Connection, OperationalError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout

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
    """Every method raises `DatabaseUnavailableError` when the database cannot be reached, so
    nothing above the repository depends on the database driver."""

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

# A city's name, place and coordinates are those of its latest collection. Once its name alone
# has found it, it keeps that: a later qualified request ("Paris, France") does not undo it.
_UPSERT_CITY = """
INSERT INTO cities (id, name, country_code, country, region, latitude, longitude, resolves_by_name)
VALUES (%(id)s, %(name)s, %(country_code)s, %(country)s, %(region)s, %(latitude)s, %(longitude)s,
        %(resolves_by_name)s)
ON CONFLICT (id) DO UPDATE SET
    name             = excluded.name,
    country_code     = excluded.country_code,
    country          = excluded.country,
    region           = excluded.region,
    latitude         = excluded.latitude,
    longitude        = excluded.longitude,
    resolves_by_name = cities.resolves_by_name OR excluded.resolves_by_name
"""

# A legacy city's readings move to the id that supersedes it. One at a time the city already has
# (it was collected under that id before) is the same reading: the one stored under the id wins.
_MOVE_READINGS = """
UPDATE weather_readings r SET city_id = %(new)s
WHERE r.city_id = %(old)s
  AND NOT EXISTS (
      SELECT 1 FROM weather_readings n WHERE n.city_id = %(new)s AND n.observed_at = r.observed_at
  )
"""
_DELETE_READINGS = "DELETE FROM weather_readings WHERE city_id = %(old)s"
_DELETE_CITY = "DELETE FROM cities WHERE id = %(old)s"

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
# (served by the index on `lower(name)`) or ids. Each city's latest reading is one row read from
# the primary key `(city_id, observed_at)`, backwards: PostgreSQL scans a B-tree index in either
# direction (postgresql.org/docs/current/indexes-ordering.html). It reads one row per city, however
# long the history; only the cities are sorted.
_SELECT_LATEST_READINGS = """
SELECT
    c.id AS city_id, c.name, c.country_code, c.country, c.region, c.latitude, c.longitude,
    c.resolves_by_name,
    r.observed_at, r.temperature_c, r.humidity_percent, r.wind_speed_mps, r.issues
FROM cities c
CROSS JOIN LATERAL (
    SELECT * FROM weather_readings r
    WHERE r.city_id = c.id
    ORDER BY r.observed_at DESC
    LIMIT 1
) r
WHERE
    (cardinality(%(names)s::text[]) = 0 AND cardinality(%(ids)s::text[]) = 0)
    OR lower(c.name) = ANY(%(names)s) OR c.id = ANY(%(ids)s)
ORDER BY c.name, c.id
"""

_SELECT_READINGS_PAGE = """
SELECT
    c.id AS city_id, c.name, c.country_code, c.country, c.region, c.latitude, c.longitude,
    c.resolves_by_name,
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
SELECT id AS city_id, name, country_code, country, region, latitude, longitude, resolves_by_name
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
            # Rows are written in key order. Two runs storing the same cities each lock the rows
            # they write; in different orders, each could wait for a row the other holds, a
            # deadlock PostgreSQL ends by failing one of them. In one order, the second waits.
            # postgresql.org/docs/current/explicit-locking.html#LOCKING-DEADLOCKS
            cities = {reading.city.id: reading.city for reading in readings}
            cursor.executemany(_UPSERT_CITY, [asdict(cities[key]) for key in sorted(cities)])
            for new, old in sorted((supersedes or {}).items(), key=lambda pair: pair[1]):
                cursor.execute(_MOVE_READINGS, {"new": new, "old": old})
                cursor.execute(_DELETE_READINGS, {"old": old})
                cursor.execute(_DELETE_CITY, {"old": old})
            in_key_order = sorted(readings, key=lambda r: (r.city.id, r.observed_at))
            cursor.executemany(_UPSERT_READING, [_reading_params(r, run.id) for r in in_key_order])

    def get_run(self, run_id: UUID) -> CollectionRun | None:
        row = self._read(lambda c: c.execute(_SELECT_RUN, {"id": run_id}).fetchone())
        return _run_from_row(row) if row else None

    def list_runs(self, *, limit: int, offset: int) -> Page[CollectionRun]:
        params = {"limit": limit, "offset": offset}

        def read(connection: DictConnection) -> tuple[list[dict[str, Any]], int]:
            rows = connection.execute(_SELECT_RUNS_PAGE, params).fetchall()
            return rows, _count(connection, _COUNT_RUNS, params)

        rows, total = self._read(read)
        return Page([_run_from_row(row) for row in rows], total)

    def latest_readings(
        self, cities: Sequence[str] = (), city_ids: Sequence[str] = ()
    ) -> list[WeatherReading]:
        params = _city_filter(cities, city_ids)
        rows = self._read(lambda c: c.execute(_SELECT_LATEST_READINGS, params).fetchall())
        return [_reading_from_row(row) for row in rows]

    def list_readings(
        self,
        *,
        cities: Sequence[str] = (),
        city_ids: Sequence[str] = (),
        limit: int,
        offset: int,
    ) -> Page[WeatherReading]:
        params = {**_city_filter(cities, city_ids), "limit": limit, "offset": offset}

        def read(connection: DictConnection) -> tuple[list[dict[str, Any]], int]:
            rows = connection.execute(_SELECT_READINGS_PAGE, params).fetchall()
            return rows, _count(connection, _COUNT_READINGS, params)

        rows, total = self._read(read)
        return Page([_reading_from_row(row) for row in rows], total)

    def known_cities(self) -> list[City]:
        rows = self._read(lambda c: c.execute(_SELECT_KNOWN_CITIES).fetchall())
        return [_city_from_row(row) for row in rows]

    def ping(self) -> None:
        self._read(lambda c: c.execute("SELECT 1"))

    def _read[T](self, read: Callable[[DictConnection], T]) -> T:
        """Run a read; once more if the pooled connection it got was dead.

        The pool does not notice connections the server dropped while they sat idle (a restart
        does that: psycopg.org/psycopg3/docs/advanced/pool.html#connection-quality). The first
        read to meet one drops it and every other dead one (`ConnectionPool.check`), then runs
        again on a live connection: a read is safe to repeat. Writes are not repeated; a run is
        always preceded by `ping`, which clears the dead connections first.
        """
        try:
            with self._connect() as connection:
                return read(connection)
        except _DeadConnectionError:
            self._pool.check()
            with self._connect() as connection:
                return read(connection)

    @contextmanager
    def _connect(self) -> Iterator[DictConnection]:
        """A pooled connection in a transaction: commits on success, rolls back on error.

        A database that cannot be reached becomes `DatabaseUnavailableError`, wherever it shows:
        no connection from the pool in time (`PoolTimeout`), a refused or lost connection, a server
        shutting down. psycopg raises all of them as `OperationalError` (the pool's own errors
        subclass it: psycopg.org/psycopg3/docs/api/pool.html). So does a transaction PostgreSQL
        aborted (a deadlock, say): worth retrying later too, so the same `503` fits. Any other
        database error is a bug here, not an outage, and stays one.
        """
        connection: DictConnection | None = None
        try:
            with self._pool.connection() as connection:
                yield connection
        except OperationalError as error:
            if connection is not None and connection.broken:
                raise _DeadConnectionError(str(error)) from error
            raise DatabaseUnavailableError(str(error)) from error


class _DeadConnectionError(DatabaseUnavailableError):
    """The pool handed out a connection the server had already dropped."""


# How long a request waits for a connection before the database counts as unavailable (`503`).
# psycopg_pool's default, 30 s, would hold every request that long while the database is down.
CONNECTION_WAIT_SECONDS = 5

# A lost connection is re-made in the background, waiting twice as long after each failure; past
# this, the pool gives up on it and the next request starts a fresh attempt at once. psycopg_pool's
# default, 5 minutes, would leave the API waiting up to minutes after an outage ends (measured: a
# 20 s outage kept answering 503 for 20 s more; with 10 s, the first request after it succeeds).
RECONNECT_GIVE_UP_SECONDS = 10

# Connections kept open, and the most the pool may open under load. Routes run in a thread pool
# (40 threads by default), most of them one short query each; 10 is far below PostgreSQL's
# default `max_connections` (100), so the API, the setup job and a `psql` session all fit.
MIN_CONNECTIONS = 2
MAX_CONNECTIONS = 10

# At start-up, how long to wait for the first connections: a wrong URL or a database that is not
# running stops the start, saying so, instead of failing every request later.
# psycopg.org/psycopg3/docs/advanced/pool.html#pool-startup-check
STARTUP_WAIT_SECONDS = 10


def create_pool(database_url: str) -> ConnectionPool[DictConnection]:
    """A connection pool whose rows come back as dicts. It opens when entered as a context.

    No `check` callback (`ConnectionPool.check_connection`), though psycopg suggests one against
    connections the server dropped (psycopg.org/psycopg3/docs/advanced/pool.html#connection-
    quality): when a check fails, the pool waits 1 s, then 2 s, 4 s... before trying its next
    connection (`_getconn_with_check_loop` in psycopg_pool 3.3). Measured on PostgreSQL 18 with
    the 4 pooled connections killed by a restart, the next request timed out after 5 s. Instead,
    `PostgresWeatherRepository._read` meets a dead connection once, drops every dead one with
    `ConnectionPool.check()` and runs again (measured: the request after a restart succeeds).
    """
    return ConnectionPool(
        database_url,
        connection_class=Connection[dict[str, Any]],
        kwargs={
            "row_factory": dict_row,
            # Timestamps come back in UTC whatever the server's time zone, as the API documents.
            "options": "-c TimeZone=UTC",
            "connect_timeout": CONNECTION_WAIT_SECONDS,
        },
        min_size=MIN_CONNECTIONS,
        max_size=MAX_CONNECTIONS,
        timeout=CONNECTION_WAIT_SECONDS,
        reconnect_timeout=RECONNECT_GIVE_UP_SECONDS,
        open=False,
    )


@contextmanager
def open_pool(database_url: str) -> Iterator[ConnectionPool[DictConnection]]:
    """`create_pool`, opened, with its first connections made: raises `DatabaseUnavailableError`
    when the database cannot be reached within `STARTUP_WAIT_SECONDS`. Closed on exit."""
    with create_pool(database_url) as pool:
        try:
            pool.wait(timeout=STARTUP_WAIT_SECONDS)
        except PoolTimeout as error:
            raise DatabaseUnavailableError(
                f"Could not connect to the database in {STARTUP_WAIT_SECONDS} s. Check that "
                "PostgreSQL is running and that WEATHER_DATABASE_URL points to it."
            ) from error
        yield pool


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
        resolves_by_name=row["resolves_by_name"],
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
