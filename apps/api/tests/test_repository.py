"""PostgreSQL integration tests. They run only when TEST_DATABASE_URL points to a database.

TEST_DATABASE_URL=postgresql://weather@localhost:5440/weather_test uv run pytest (or `pnpm test`)
"""

import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from uuid import uuid7

import pytest

from tests.conftest import LONDON, NEW_YORK, OBSERVED_AT, TOKYO, reading
from weather.models import CityFailure, CollectionRun
from weather.storage.cli import main as db_command
from weather.storage.migrate import downgrade_database, upgrade_database
from weather.storage.repository import PostgresWeatherRepository, create_pool

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


@pytest.fixture
def repository() -> Iterator[PostgresWeatherRepository]:
    assert DATABASE_URL
    with create_pool(DATABASE_URL) as pool:
        downgrade_database(DATABASE_URL)
        upgrade_database(DATABASE_URL)
        yield PostgresWeatherRepository(pool)


def make_run(failures: list[CityFailure] | None = None, offset_minutes: int = 0) -> CollectionRun:
    started_at = OBSERVED_AT + timedelta(minutes=offset_minutes)
    return CollectionRun(uuid7(), ["Tokyo"], 1, failures or [], started_at, started_at)


def test_round_trips_a_run(repository):
    run = make_run([CityFailure("Xanadu Prime", "City not found")])

    repository.save_run(run, [reading(TOKYO, 15, 60, 3)])

    assert repository.get_run(run.id) == run
    assert repository.get_run(uuid7()) is None


def test_upserts_the_same_observation_instead_of_duplicating_it(repository):
    repository.save_run(make_run(), [reading(TOKYO, 15, 60, 3)])
    repository.save_run(make_run(offset_minutes=1), [reading(TOKYO, 16, 61, 4)])

    page = repository.list_readings(cities=["Tokyo"], limit=10, offset=0)

    assert page.total == 1
    assert page.items[0].temperature_c == 16


def test_returns_the_latest_reading_of_each_city(repository):
    later = OBSERVED_AT + timedelta(minutes=15)
    repository.save_run(
        make_run(),
        [reading(TOKYO, 15, 60, 3), reading(TOKYO, 17, 55, 2, later), reading(LONDON, 12, 70, 4)],
    )

    latest = repository.latest_readings()

    assert [(r.city.name, r.temperature_c) for r in latest] == [("London", 12), ("Tokyo", 17)]
    assert [r.city.name for r in repository.latest_readings(["Tokyo"])] == ["Tokyo"]


def test_city_filters_ignore_case_and_take_several_cities(repository):
    repository.save_run(
        make_run(),
        [reading(TOKYO, 15, 60, 3), reading(LONDON, 12, 70, 4), reading(NEW_YORK, 10, 80, 5)],
    )

    latest = repository.latest_readings(["tokyo", " LONDON"])
    page = repository.list_readings(cities=["tokyo", " LONDON"], limit=10, offset=0)

    assert [r.city.name for r in latest] == ["London", "Tokyo"]
    assert sorted(r.city.name for r in page.items) == ["London", "Tokyo"]
    assert page.total == 2


def test_paginates_runs_newest_first_with_the_full_total(repository):
    runs = [make_run(offset_minutes=minute) for minute in range(3)]
    for run in runs:
        repository.save_run(run, [])

    page = repository.list_runs(limit=2, offset=0)
    beyond = repository.list_runs(limit=2, offset=10)

    assert [run.id for run in page.items] == [runs[2].id, runs[1].id]
    assert page.total == 3
    assert beyond.items == []
    assert beyond.total == 3


def test_pings_the_database(repository):
    repository.ping()


def test_lists_known_cities_with_their_latest_coordinates(repository):
    repository.save_run(make_run(), [reading(TOKYO, 15, 60, 3), reading(LONDON, 12, 70, 4)])

    assert {city.name for city in repository.known_cities()} == {"Tokyo", "London"}


def test_migrations_apply_and_roll_back_cleanly(repository):
    assert DATABASE_URL
    downgrade_database(DATABASE_URL)
    upgrade_database(DATABASE_URL)

    repository.ping()
    assert repository.known_cities() == []


def test_reset_leaves_an_empty_migrated_database(repository, monkeypatch):
    # Point the command at the test database, never at the one in WEATHER_DATABASE_URL.
    monkeypatch.setenv("WEATHER_DATABASE_URL", DATABASE_URL)
    repository.save_run(make_run(), [reading(TOKYO, 15, 60, 3)])

    assert db_command(["reset"]) == 0
    assert repository.latest_readings() == []


def test_setup_is_safe_to_run_again(repository, monkeypatch):
    monkeypatch.setenv("WEATHER_DATABASE_URL", DATABASE_URL)
    repository.save_run(make_run(), [reading(TOKYO, 15, 60, 3)])

    # Migrations are already applied and data exists: setup must change nothing, offline or not.
    assert db_command(["setup"]) == 0
    assert db_command(["setup"]) == 0
    assert repository.list_runs(limit=10, offset=0).total == 1


def test_stores_a_suspect_reading_with_its_issues(repository):
    suspect = replace(reading(TOKYO, 15, 140, -1), issues=("Humidity 140 %", "Wind -1 m/s"))

    repository.save_run(make_run(), [suspect])

    assert repository.latest_readings()[0].issues == ("Humidity 140 %", "Wind -1 m/s")
