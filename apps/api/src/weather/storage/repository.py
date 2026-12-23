"""Persistence: the port the application depends on and its PostgreSQL implementation."""

import os
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any, LiteralString, Protocol
from uuid import UUID

from psycopg import Connection, OperationalError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout

from weather.errors import DatabaseUnavailableError, RunOutcomeUnknownError
from weather.models import (
    City,
    CityFailure,
    CityResolution,
    CollectionRun,
    Page,
    WeatherReading,
)

# No limit on how late a reading may be, when the caller sets none.
END_OF_TIME = datetime.max.replace(tzinfo=UTC)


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
        self,
        cities: Sequence[str] = (),
        city_ids: Sequence[str] = (),
        *,
        not_after: datetime = END_OF_TIME,
    ) -> list[WeatherReading]:
        """The most recent reading of each city valid at or before `not_after`, or only of the
        cities with these names (any case) or ids. Namesakes are different cities, each with its
        own reading. A reading stamped later is kept (the history lists it), never the latest."""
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
# Locked first: a run storing a reading under the legacy id meanwhile (its geocoder down) holds
# that city row until it commits, so the move waits for it and then moves its reading too; one
# starting after waits for the move, then stores the city afresh. Without the lock, that reading,
# committed between the move and the delete, failed the delete on its foreign key (a `500`).
# postgresql.org/docs/current/explicit-locking.html#LOCKING-ROWS
_LOCK_CITY = "SELECT id FROM cities WHERE id = %(old)s FOR UPDATE"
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

# A transaction's id as text (`xid8`, 64 bits, never wraps around), and its commit status.
_CURRENT_TRANSACTION = "SELECT pg_current_xact_id()::text AS xid"
_TRANSACTION_STATUS = "SELECT pg_xact_status(%(xid)s::xid8) AS status"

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
    WHERE r.city_id = c.id AND r.observed_at <= %(not_after)s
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
        # One deadline for the whole save: its tries, and the look-up after a lost COMMIT.
        step = _Step()
        transaction: list[str] = []  # the id of the last try's transaction

        def save(connection: DictConnection) -> None:
            transaction[:] = [self._save_run(connection, run, readings, supersedes)]

        try:
            self._write(save, step)
        except _DeadConnectionError as lost:
            if not lost.at_commit:
                raise
            # Lost during COMMIT: stored or not, nothing on this connection says. The
            # transaction's status does, asked on another connection within what is left of the
            # step: a stored run is a success, not a `503` inviting a second collection.
            try:
                status = self._commit_status(transaction[0], step)
            except DatabaseUnavailableError:
                raise RunOutcomeUnknownError(run.id) from lost
            if status == "aborted":
                raise  # nothing stored: collecting again is safe
            if status != "committed":
                # Still committing when the step ran out (a slow COMMIT), or forgotten: the run
                # may yet be stored. Say so, rather than a plain error inviting a second run.
                raise RunOutcomeUnknownError(run.id) from lost

    def _commit_status(self, transaction: str, step: _Step) -> str | None:
        """`committed`, `aborted`, `in progress` or None (too old to be known): what
        `pg_xact_status` says of the transaction, documented "to determine whether their
        transaction committed or aborted after the application and database server become
        disconnected while a COMMIT is in progress" (postgresql.org/docs/current/
        functions-info.html). A COMMIT still in progress, slowed rather than lost, is asked
        about again until the step runs out: it may yet finish either way."""
        while True:
            row = self._read(
                lambda c: c.execute(_TRANSACTION_STATUS, {"xid": transaction}).fetchone(), step
            )
            status = row["status"] if row else None
            if status != "in progress" or step.left() < COMMIT_STATUS_POLL_SECONDS:
                return status
            time.sleep(COMMIT_STATUS_POLL_SECONDS)

    @staticmethod
    def _save_run(
        connection: DictConnection,
        run: CollectionRun,
        readings: Sequence[WeatherReading],
        supersedes: Mapping[str, str] | None,
    ) -> str:
        """Write the run in the connection's transaction; return that transaction's id."""
        with connection.cursor() as cursor:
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
                cursor.execute(_LOCK_CITY, {"old": old})
                cursor.execute(_MOVE_READINGS, {"new": new, "old": old})
                cursor.execute(_DELETE_READINGS, {"old": old})
                cursor.execute(_DELETE_CITY, {"old": old})
            in_key_order = sorted(readings, key=lambda r: (r.city.id, r.observed_at))
            cursor.executemany(_UPSERT_READING, [_reading_params(r, run.id) for r in in_key_order])
            # Its id, to ask whether it committed should the COMMIT's answer be lost.
            row = cursor.execute(_CURRENT_TRANSACTION).fetchone()
            return str(row["xid"]) if row else ""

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
        self,
        cities: Sequence[str] = (),
        city_ids: Sequence[str] = (),
        *,
        not_after: datetime = END_OF_TIME,
    ) -> list[WeatherReading]:
        params = {**_city_filter(cities, city_ids), "not_after": not_after}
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

    def _read[T](self, read: Callable[[DictConnection], T], step: _Step | None = None) -> T:
        """Run a read, again on another connection if the pooled one it got was dead, all within
        one step's deadline (`_Step`).

        The pool does not notice connections the server dropped while they sat idle (a restart
        does that: psycopg.org/psycopg3/docs/advanced/pool.html#connection-quality). A dead one
        fails at once, and the pool discards it when it comes back broken; the read is safe to
        run again on the next. Each try is a whole transaction under the watchdog: nothing here
        talks to the server without a deadline (`ConnectionPool.check()` would, on every idle
        connection).
        """
        return self._retrying_dead_connections(read, step or _Step(), commit_may_repeat=True)

    def _write[T](self, write: Callable[[DictConnection], T], step: _Step | None = None) -> T:
        """Run a write transaction, again if its connection was found dead before COMMIT.

        A connection that died before COMMIT took its transaction with it: nothing was stored,
        and the write is safe to repeat (a database restart during a collection, say, back
        before the save). One that died during COMMIT may or may not have stored it: that is
        never repeated.
        """
        return self._retrying_dead_connections(write, step or _Step(), commit_may_repeat=False)

    def _retrying_dead_connections[T](
        self, work: Callable[[DictConnection], T], step: _Step, *, commit_may_repeat: bool
    ) -> T:
        # Every pooled connection may be dead after a restart: one more try than there can be,
        # each within what is left of the step.
        for _ in range(MAX_CONNECTIONS):
            try:
                with self._connect(step) as connection:
                    return work(connection)
            except _DeadConnectionError as dead:
                if dead.at_commit and not commit_may_repeat:
                    raise
        with self._connect(step) as connection:
            return work(connection)

    @contextmanager
    def _connect(self, step: _Step | None = None) -> Iterator[DictConnection]:
        """A pooled connection in a transaction: commits on success, rolls back on error.

        A database that cannot be reached becomes `DatabaseUnavailableError`, wherever it shows:
        no connection from the pool in time (`PoolTimeout`), a refused or lost connection, a server
        shutting down. psycopg raises all of them as `OperationalError` (the pool's own errors
        subclass it: psycopg.org/psycopg3/docs/api/pool.html). So does a transaction PostgreSQL
        aborted (a deadlock, say): worth retrying later too, so the same `503` fits. Any other
        database error is a bug here, not an outage, and stays one.

        Within `step`: the wait for a connection and the watchdog's deadline are cut to the time
        the step has left; with none left, the database counts as unavailable.
        """
        step = step or _Step()
        connection: DictConnection | None = None
        watchdog: _Watchdog | None = None
        committing = False
        try:
            wait = min(CONNECTION_WAIT_SECONDS, step.left())
            if wait <= 0:
                raise step.spent()
            with self._pool.connection(timeout=wait) as connection:
                deadline = min(TRANSACTION_DEADLINE_SECONDS, step.left())
                if deadline <= 0:
                    raise step.spent()
                watchdog = _Watchdog(connection, deadline)
                try:
                    yield connection
                    # Committed here, under the watchdog: left to the pool, the commit would
                    # come after `stop()` and could wait on a frozen server without limit.
                    committing = True
                    connection.commit()
                except BaseException:
                    # The rollback too. If it fails (the connection is gone), the first error is
                    # the one that tells what happened; the pool discards a broken connection.
                    with suppress(OperationalError):
                        connection.rollback()
                    raise
                finally:
                    # Before the connection goes back to the pool: it must never cut another's.
                    watchdog.stop()
        except OperationalError as error:
            if watchdog is not None and watchdog.cut:
                silence = f"The database answered nothing in {watchdog.seconds:g} s"
                if committing:
                    # Cut while confirming COMMIT: the server may have stored it.
                    raise _DeadConnectionError(silence, at_commit=True) from error
                raise DatabaseUnavailableError(silence) from error
            if connection is not None and connection.broken:
                raise _DeadConnectionError(str(error), at_commit=committing) from error
            raise DatabaseUnavailableError(str(error)) from error


class _Step:
    """One database step (a read, a save) and its single deadline, retries included: the wait
    for a connection plus one transaction's deadline. So a step lasts at most
    `CONNECTION_WAIT_SECONDS + TRANSACTION_DEADLINE_SECONDS` (15 s), however many dead
    connections it meets, and a collection's time bound (`run_budget_seconds`) holds."""

    def __init__(self) -> None:
        self.seconds = CONNECTION_WAIT_SECONDS + TRANSACTION_DEADLINE_SECONDS
        self._ends = time.monotonic() + self.seconds

    def left(self) -> float:
        return self._ends - time.monotonic()

    def spent(self) -> DatabaseUnavailableError:
        return DatabaseUnavailableError(f"The database step ran out of its {self.seconds:g} s")


class _DeadConnectionError(DatabaseUnavailableError):
    """The connection was lost: dropped by the server while pooled, or during the transaction.
    `at_commit` says whether it was lost during COMMIT, when the outcome is unknown."""

    def __init__(self, message: str, *, at_commit: bool) -> None:
        super().__init__(message)
        self.at_commit = at_commit


class _Watchdog:
    """Ends a transaction the server never answers, by shutting its connection's socket down.

    A server that is frozen while its host's TCP stack keeps answering (a stopped process, a
    paused container) acknowledges every packet, so TCP keepalives and `tcp_user_timeout` see
    nothing wrong, and it cannot enforce its own `statement_timeout`. Measured with `docker pause`:
    a query waited until the server thawed (40 s). Past the deadline the socket is shut down, the
    wait ends with an `OperationalError`, and the pool discards the broken connection.
    """

    def __init__(self, connection: DictConnection, seconds: float) -> None:
        self.seconds = seconds
        self._connection = connection
        self._lock = threading.Lock()
        self._stopped = False
        self.cut = False
        self._timer = threading.Timer(seconds, self._shut_down)
        self._timer.daemon = True
        self._timer.start()

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
        self._timer.cancel()

    def _shut_down(self) -> None:
        with self._lock:
            if self._stopped:
                return
            self.cut = True
            # A second descriptor for the same socket: shutting it down ends the blocked read
            # on the connection's own, which libpq then reports as a lost connection.
            with suppress(OSError), socket.socket(fileno=os.dup(self._connection.fileno())) as sock:
                sock.shutdown(socket.SHUT_RDWR)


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

# Every query here is a single, indexed statement or a small batch: 5 s is far past the slowest,
# and stops one that runs away (a bad plan, a table locked by hand) from holding a connection.
# A lock is given up sooner, 2 s, below the statement's limit ("it is rather pointless to set
# lock_timeout to the same or larger value"): two runs writing the same rows wait for each other
# only for the other's commit, a few milliseconds. Either one cancelled is an `OperationalError`
# (`QueryCanceled`), so a `503`. Migrations use their own connection, without these limits.
STATEMENT_TIMEOUT_MS = 5_000
LOCK_TIMEOUT_MS = 2_000

# A connection whose server vanished: TCP keepalives after 10 s idle, every 5 s, 3 lost, declare
# it dead in about 25 s; data sent and not acknowledged for 10 s does the same mid-query (libpq's
# keepalives_* and tcp_user_timeout: postgresql.org/docs/current/libpq-connect.html). Defaults
# are the system's, hours on Linux. A server frozen while its host's TCP stack still answers
# (`docker pause`) acknowledges both, and cannot enforce its `statement_timeout`: `_Watchdog`
# bounds that case.
KEEPALIVE_IDLE_SECONDS = 10
KEEPALIVE_INTERVAL_SECONDS = 5
KEEPALIVE_COUNT = 3
TCP_USER_TIMEOUT_MS = 10_000

# A whole transaction: a few statements, each limited to `STATEMENT_TIMEOUT_MS` by the server.
# Past twice that, the server is not answering at all (see `_Watchdog`).
TRANSACTION_DEADLINE_SECONDS = 2 * STATEMENT_TIMEOUT_MS / 1000

# The same failures seen from the server. A client cut off mid-transaction (a network partition,
# a killed process, our watchdog) leaves its backend "idle in transaction", holding the row locks
# of its writes: every later run storing those cities would wait out `lock_timeout` and fail,
# for the 2 hours of the server's default keepalive. So the server ends a session idle within a
# transaction after 15 s: none of ours lasts past `TRANSACTION_DEADLINE_SECONDS` (10 s), and
# between our statements a transaction is never idle for more than an instant (the docs: "to
# ensure that idle sessions do not hold locks for an unreasonable amount of time"). Its TCP
# keepalives and `tcp_user_timeout` take the client's values above, so an idle session whose
# client vanished ends too (postgresql.org/docs/current/runtime-config-client.html and
# runtime-config-connection.html; ignored over a Unix socket; supported on Linux, where the
# server runs). Not `client_connection_check_interval`: `statement_timeout` already bounds any
# statement to 5 s, and that check would abort a COMMIT already under way when our watchdog
# closes the socket, the very case `pg_xact_status` settles.
IDLE_IN_TRANSACTION_TIMEOUT_MS = 15_000

# After a lost COMMIT, how often to ask whether a COMMIT still in progress has finished.
COMMIT_STATUS_POLL_SECONDS = 0.2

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
    `PostgresWeatherRepository` retries work that meets a dead connection on another one, each try
    a transaction under the watchdog, up to `MAX_CONNECTIONS` + 1 tries (measured: the request after
    a restart succeeds).
    """
    return ConnectionPool(
        database_url,
        connection_class=Connection[dict[str, Any]],
        kwargs={
            "row_factory": dict_row,
            # Timestamps come back in UTC whatever the server's time zone, as the API documents.
            # A statement, or a wait for a lock, that runs past its limit is cancelled by the
            # server (postgresql.org/docs/current/runtime-config-client.html).
            # A session left idle in a transaction, or whose client vanished, is ended by the
            # server, releasing its locks (see `IDLE_IN_TRANSACTION_TIMEOUT_MS`).
            "options": (
                f"-c TimeZone=UTC -c statement_timeout={STATEMENT_TIMEOUT_MS} "
                f"-c lock_timeout={LOCK_TIMEOUT_MS} "
                f"-c idle_in_transaction_session_timeout={IDLE_IN_TRANSACTION_TIMEOUT_MS} "
                f"-c tcp_keepalives_idle={KEEPALIVE_IDLE_SECONDS} "
                f"-c tcp_keepalives_interval={KEEPALIVE_INTERVAL_SECONDS} "
                f"-c tcp_keepalives_count={KEEPALIVE_COUNT} "
                f"-c tcp_user_timeout={TCP_USER_TIMEOUT_MS}"
            ),
            "connect_timeout": CONNECTION_WAIT_SECONDS,
            # A server that stops answering at the network level (host down, partition) is found
            # by TCP rather than waited for: see the constants above.
            "keepalives": 1,
            "keepalives_idle": KEEPALIVE_IDLE_SECONDS,
            "keepalives_interval": KEEPALIVE_INTERVAL_SECONDS,
            "keepalives_count": KEEPALIVE_COUNT,
            "tcp_user_timeout": TCP_USER_TIMEOUT_MS,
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
