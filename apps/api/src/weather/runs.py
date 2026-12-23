"""A run: one collection, persisted together with its audit record."""

import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid7

from weather.collect.cities import DEFAULT_CITIES
from weather.collect.collector import TimeLimit, WeatherCollector
from weather.errors import ServiceBusyError
from weather.models import City, CollectionRun
from weather.storage.repository import WeatherRepository


def utc_now() -> datetime:
    return datetime.now(UTC)


def _nothing() -> None:
    pass


@dataclass(frozen=True, slots=True)
class StoredRun:
    run: CollectionRun
    # Every city known once the run is stored: those known before it, and those it stored. What
    # names them in the answer, so a committed run is never answered with an error by a second
    # read of the database.
    known_cities: list[City]


def execute_run(  # noqa: PLR0913 - collaborators, then the clocks
    collector: WeatherCollector,
    repository: WeatherRepository,
    city_names: Sequence[str] = (),
    *,
    clock: Callable[[], datetime] = utc_now,
    before_collecting: Callable[[], None] = _nothing,
    monotonic: Callable[[], float] = time.monotonic,
    time_limit_seconds: float | None = None,
) -> StoredRun:
    """Collect, then store the readings and the run's record in one transaction.

    The database is read first, the cities it knows (`DatabaseUnavailableError` if it cannot be
    reached): a collection that could not be stored would spend Open-Meteo's quota for nothing.
    `before_collecting` runs next, before any call to Open-Meteo: the API takes its rate-limit
    slot there. The database can still fail between that read and the write; the run is then
    lost, and the error says so.

    `finished_at` is `started_at` plus the time measured on a monotonic clock: the wall clock can
    step back (an NTP correction) during a run, which would end it before it began.

    With `time_limit_seconds`, no call to Open-Meteo starts once that much time is spent.
    """
    known_before = repository.known_cities()
    before_collecting()
    started_at, started = clock(), monotonic()
    time_limit = TimeLimit(time_limit_seconds, monotonic) if time_limit_seconds else None
    # The cities just read, not a second read: one database step fewer before collecting.
    collection = collector.collect(city_names, time_limit=time_limit, known=known_before)
    run = CollectionRun(
        # UUIDv7 is time-ordered, so ids sort like the runs themselves.
        id=uuid7(),
        requested_cities=list(city_names) or [city.name for city in DEFAULT_CITIES],
        readings_collected=len(collection.readings),
        failures=collection.failures,
        started_at=started_at,
        finished_at=started_at + timedelta(seconds=max(0.0, monotonic() - started)),
        resolutions=collection.resolutions,
    )
    repository.save_run(run, collection.readings, collection.supersedes)
    superseded = set(collection.supersedes.values())
    known = [city for city in known_before if city.id not in superseded]
    return StoredRun(run, [*known, *(reading.city for reading in collection.readings)])


class RunsInFlight:
    """The collections running now, so the server can wait for them before it closes the
    database: a run cut off there would have spent Open-Meteo's quota and be lost."""

    def __init__(self) -> None:
        self._running = 0
        self._changed = threading.Condition()
        # Set when the server shuts down: a run not started by then never starts.
        self.closing = False

    @contextmanager
    def tracking(self) -> Iterator[None]:
        """Counts the run while it lasts; refuses to start one once the server is closing."""
        with self._changed:
            if self.closing:
                raise ServiceBusyError(SHUTTING_DOWN, retry_after_seconds=SHUTDOWN_RETRY_SECONDS)
            self._running += 1
        try:
            yield
        finally:
            with self._changed:
                self._running -= 1
                self._changed.notify_all()

    def close_and_wait(self, timeout: float) -> bool:
        """Start no more runs, and wait for the running ones: whether they all ended within
        `timeout` seconds."""
        with self._changed:
            self.closing = True
            return self._changed.wait_for(lambda: self._running == 0, timeout)


SHUTTING_DOWN = "The server is shutting down. Try again shortly."
# A restarted server is usually up again within this.
SHUTDOWN_RETRY_SECONDS = 30
