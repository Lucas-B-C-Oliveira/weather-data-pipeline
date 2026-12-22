from datetime import UTC, datetime, timedelta

import pytest

from tests.conftest import TOKYO, reading
from tests.fakes import FakeGeocoder, FakeProvider, InMemoryRepository
from weather.collect.cities import DEFAULT_CITIES
from weather.collect.collector import WeatherCollector
from weather.models import RunStatus
from weather.runs import execute_run


def ticking_clock():
    instants = iter(
        [datetime(2026, 12, 22, 12, tzinfo=UTC), datetime(2026, 12, 22, 12, 0, 1, tzinfo=UTC)]
    )
    return lambda: next(instants)


@pytest.mark.parametrize(
    ("cities", "status", "collected"),
    [
        (["Tokyo"], RunStatus.SUCCEEDED, 1),
        (["Tokyo", "Xanadu Prime"], RunStatus.PARTIAL, 1),
        (["Xanadu Prime"], RunStatus.FAILED, 0),
    ],
)
def test_records_the_outcome_of_a_run(cities, status, collected):
    repository = InMemoryRepository()
    collector = WeatherCollector(FakeProvider([reading(TOKYO, 15, 60, 3)]), FakeGeocoder())

    run = execute_run(collector, repository, cities, clock=ticking_clock())

    assert run.status is status
    assert run.readings_collected == collected
    assert run.requested_cities == cities
    assert run.finished_at - run.started_at == timedelta(seconds=1)
    assert repository.runs[run.id] == run
    assert len(repository.readings) == collected


def test_records_the_predefined_cities_as_requested_when_none_is_named():
    run = execute_run(WeatherCollector(FakeProvider(), FakeGeocoder()), InMemoryRepository())

    assert run.requested_cities == [city.name for city in DEFAULT_CITIES]
