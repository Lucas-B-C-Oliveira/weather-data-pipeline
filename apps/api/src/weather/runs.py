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


def execute_run(
    collector: WeatherCollector,
    repository: WeatherRepository,
    city_names: Sequence[str] = (),
    clock: Callable[[], datetime] = utc_now,
) -> CollectionRun:
    """Collect, then store the readings and the run's record in one transaction."""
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
