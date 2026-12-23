"""A run: one collection, persisted together with its audit record."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from uuid import uuid7

from weather.collect.cities import DEFAULT_CITIES
from weather.collect.collector import WeatherCollector
from weather.models import CollectionRun
from weather.storage.repository import WeatherRepository


def utc_now() -> datetime:
    return datetime.now(UTC)


def _nothing() -> None:
    pass


def execute_run(
    collector: WeatherCollector,
    repository: WeatherRepository,
    city_names: Sequence[str] = (),
    clock: Callable[[], datetime] = utc_now,
    before_collecting: Callable[[], None] = _nothing,
) -> CollectionRun:
    """Collect, then store the readings and the run's record in one transaction.

    The database is checked first (`DatabaseUnavailableError` if it cannot be reached): a
    collection that could not be stored would spend Open-Meteo's quota for nothing.
    `before_collecting` runs next, before any call to Open-Meteo: the API takes its rate-limit
    slot there. The database can still fail between the check and the write; the run is then
    lost, and the error says so.
    """
    repository.ping()
    before_collecting()
    started_at = clock()
    collection = collector.collect(city_names)
    run = CollectionRun(
        # UUIDv7 is time-ordered, so ids sort like the runs themselves.
        id=uuid7(),
        requested_cities=list(city_names) or [city.name for city in DEFAULT_CITIES],
        readings_collected=len(collection.readings),
        failures=collection.failures,
        started_at=started_at,
        finished_at=clock(),
        resolutions=collection.resolutions,
    )
    repository.save_run(run, collection.readings, collection.supersedes)
    return run
