"""PostgreSQL integration tests. They run only when TEST_DATABASE_URL points to a database.

TEST_DATABASE_URL=postgresql://weather@localhost:5440/weather_test uv run pytest (or `pnpm test`)
"""

import os
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import timedelta
from uuid import uuid7

import psycopg
import pytest
from psycopg import connect, sql
from psycopg.types.json import Jsonb

from tests.conftest import (
    LISBON,
    LONDON,
    NEW_YORK,
    OBSERVED_AT,
    SPRINGFIELD_IL,
    SPRINGFIELD_MO,
    TOKYO,
    reading,
)
from weather.collect.cities import DEFAULT_CITIES, storable
from weather.errors import DatabaseUnavailableError
from weather.models import City, CityFailure, CityResolution, CollectionRun
from weather.storage import repository as repository_module
from weather.storage.cli import main as db_command
from weather.storage.migrate import downgrade_database, upgrade_database
from weather.storage.repository import (
    _SELECT_LATEST_READINGS,
    PostgresWeatherRepository,
    create_pool,
)

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
PREDEFINED_MOSCOW = next(city for city in DEFAULT_CITIES if city.name == "Moscow")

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
    run = replace(
        make_run([CityFailure("Xanadu Prime", "City not found")]),
        resolutions=[CityResolution("Springfield", SPRINGFIELD_MO, (SPRINGFIELD_IL,))],
    )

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


def test_keeps_namesakes_apart(repository):
    repository.save_run(
        make_run(), [reading(SPRINGFIELD_MO, 20, 50, 2), reading(SPRINGFIELD_IL, 18, 55, 6)]
    )

    by_name = repository.latest_readings(["springfield"])
    by_id = repository.list_readings(city_ids=[SPRINGFIELD_IL.id], limit=10, offset=0)

    assert [r.city for r in by_name] == [SPRINGFIELD_IL, SPRINGFIELD_MO]
    assert [(r.city.region, r.temperature_c) for r in by_id.items] == [("Illinois", 18)]
    assert set(repository.known_cities()) == {SPRINGFIELD_MO, SPRINGFIELD_IL}


def test_moves_a_legacy_city_history_to_its_geonames_id(repository):
    legacy = City("legacy:lisbon", "Lisbon", 38.7, -9.1, "PT")
    earlier = OBSERVED_AT - timedelta(hours=1)
    repository.save_run(make_run(), [reading(legacy, 14, 70, 3, earlier)])

    repository.save_run(make_run(), [reading(LISBON, 15, 70, 3)], {LISBON.id: legacy.id})

    assert repository.known_cities() == [LISBON]
    history = repository.list_readings(city_ids=[LISBON.id], limit=10, offset=0)
    assert [r.temperature_c for r in history.items] == [15, 14]


def test_timestamps_come_back_in_utc_whatever_the_database_time_zone(repository):
    assert DATABASE_URL
    repository.save_run(make_run(), [reading(TOKYO, 15, 60, 3)])
    with connect(DATABASE_URL, autocommit=True) as connection:
        database = connection.execute("SELECT current_database()").fetchone()[0]
        connection.execute(f"ALTER DATABASE {database} SET timezone = 'America/Sao_Paulo'")
    try:
        with create_pool(DATABASE_URL) as pool:
            (latest,) = PostgresWeatherRepository(pool).latest_readings()
    finally:
        with connect(DATABASE_URL, autocommit=True) as connection:
            connection.execute(f"ALTER DATABASE {database} RESET timezone")

    assert latest.observed_at.utcoffset() == timedelta(0)
    assert latest.observed_at == OBSERVED_AT


def plan_nodes(plan: dict) -> list[dict]:
    """Every node of an `EXPLAIN (FORMAT JSON)` plan, depth first."""
    return [plan, *(node for child in plan.get("Plans", []) for node in plan_nodes(child))]


def test_latest_readings_come_from_the_primary_key_read_backwards(repository):
    """Each city's newest reading is read from the primary key `(city_id, observed_at)` scanned
    backwards: no sort of the readings, and no extra index (migration 0006 dropped it)."""
    assert DATABASE_URL
    run_id = uuid7()
    with connect(DATABASE_URL, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO collection_runs (id, requested_cities, readings_collected, started_at,"
            " finished_at) VALUES (%s, '{}', 0, %s, %s)",
            (run_id, OBSERVED_AT, OBSERVED_AT),
        )
        connection.execute(
            "INSERT INTO cities (id, name, latitude, longitude)"
            " SELECT 'geonames:' || i, 'City ' || i, 0, 0 FROM generate_series(1, 50) i"
        )
        connection.execute(
            "INSERT INTO weather_readings"
            " (city_id, observed_at, temperature_c, humidity_percent, wind_speed_mps, run_id)"
            " SELECT 'geonames:' || i, %s - j * interval '15 minutes', 10, 50, 3, %s"
            " FROM generate_series(1, 50) i, generate_series(0, 199) j",
            (OBSERVED_AT, run_id),
        )
        connection.execute("ANALYZE")
        ((plan,),) = connection.execute(
            sql.SQL("EXPLAIN (FORMAT JSON) ") + sql.SQL(_SELECT_LATEST_READINGS),
            {"names": [], "ids": [], "not_after": OBSERVED_AT},
        ).fetchall()
        extra_index = connection.execute(
            "SELECT 1 FROM pg_indexes WHERE indexname = 'weather_readings_latest_idx'"
        ).fetchone()

    nodes = plan_nodes(plan[0]["Plan"])
    readings_scans = [node for node in nodes if node.get("Relation Name") == "weather_readings"]
    assert [(n["Index Name"], n["Scan Direction"]) for n in readings_scans] == [
        ("weather_readings_pkey", "Backward")
    ]
    sorts = [node["Sort Key"] for node in nodes if node["Node Type"] == "Sort"]
    assert sorts == [["c.name", "c.id"]]
    assert extra_index is None
    assert len(repository.latest_readings()) == 50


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


def test_identifying_cities_by_id_keeps_the_stored_readings(repository):
    """Migration 0004 on data stored by name: predefined cities get their GeoNames id, others a
    legacy id, and "tokyo" stored next to "Tokyo" at the same time becomes one reading."""
    assert DATABASE_URL
    downgrade_database(DATABASE_URL, "0003")
    with connect(DATABASE_URL) as connection:
        connection.execute(
            "INSERT INTO collection_runs VALUES (%s, '{}', 3, '[]', %s, %s)",
            (uuid7(), OBSERVED_AT, OBSERVED_AT),
        )
        connection.execute(
            """
            INSERT INTO weather_readings
                (city, observed_at, country_code, latitude, longitude,
                 temperature_c, humidity_percent, wind_speed_mps, run_id)
            SELECT city, %s, cc, 1, 2, 15, 60, 3, (SELECT id FROM collection_runs)
            FROM (VALUES ('Tokyo', 'JP'), ('tokyo', 'JP'), ('Lisbon', 'PT')) AS v (city, cc)
        """,
            (OBSERVED_AT,),
        )

    upgrade_database(DATABASE_URL)

    assert {(c.id, c.name.lower()) for c in repository.known_cities()} == {
        (TOKYO.id, "tokyo"),
        ("legacy:lisbon", "lisbon"),
    }
    assert repository.list_readings(limit=10, offset=0).total == 2
    downgrade_database(DATABASE_URL, "0003")
    upgrade_database(DATABASE_URL)
    assert repository.list_readings(limit=10, offset=0).total == 2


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


def test_a_restarted_database_does_not_fail_the_next_request(repository):
    """The server dropped every pooled connection (a restart does that): the pool checks each one
    before use and replaces it, so the request still succeeds."""
    assert DATABASE_URL
    repository.save_run(make_run(), [reading(TOKYO, 15, 60, 3)])
    with connect(DATABASE_URL, autocommit=True) as connection:
        connection.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )

    assert [r.city.id for r in repository.latest_readings()] == [TOKYO.id]


def test_an_unreachable_database_is_unavailable_not_an_unexpected_error():
    # A port nothing listens on: the pool cannot connect, and gives up after its timeout.
    with (
        create_pool("postgresql://weather@127.0.0.1:1/none") as pool,
        pytest.raises(DatabaseUnavailableError),
    ):
        PostgresWeatherRepository(pool).latest_readings()


def test_a_legacy_city_moves_onto_readings_its_id_already_has(repository):
    """The legacy city and its GeoNames id both have a reading at the same time: the move keeps
    the one stored under the id, instead of failing on the primary key."""
    legacy = City("legacy:moscow", "Moscow", 55.75, 37.62, "RU")
    moscow = PREDEFINED_MOSCOW
    earlier = OBSERVED_AT - timedelta(hours=1)
    repository.save_run(make_run(), [reading(legacy, 1, 70, 3, earlier), reading(legacy, 2, 70, 3)])
    repository.save_run(make_run(), [reading(moscow, 5, 70, 3)])

    repository.save_run(make_run(), [reading(moscow, 6, 70, 3)], {moscow.id: legacy.id})

    history = repository.list_readings(limit=10, offset=0)
    assert [(r.city.id, r.temperature_c) for r in history.items] == [(moscow.id, 6), (moscow.id, 1)]
    assert [city.id for city in repository.known_cities()] == [moscow.id]


def test_remembers_that_a_name_alone_found_a_city(repository):
    found_alone = replace(SPRINGFIELD_MO, resolves_by_name=True)
    repository.save_run(
        make_run(), [reading(found_alone, 20, 50, 2), reading(SPRINGFIELD_IL, 18, 55, 6)]
    )
    # Collected again through a qualifier: its name alone still finds it.
    repository.save_run(
        make_run(offset_minutes=1), [reading(SPRINGFIELD_MO, 21, 50, 2, OBSERVED_AT)]
    )

    flags = {city.id: city.resolves_by_name for city in repository.known_cities()}
    assert flags == {SPRINGFIELD_MO.id: True, SPRINGFIELD_IL.id: False}
    assert {r.city.id: r.city.resolves_by_name for r in repository.latest_readings()} == flags


def test_migration_0007_marks_the_cities_their_name_alone_found(repository):
    assert DATABASE_URL
    downgrade_database(DATABASE_URL, "0006")
    with connect(DATABASE_URL) as connection:
        for city in (TOKYO, SPRINGFIELD_MO, SPRINGFIELD_IL, LISBON):
            connection.execute(
                "INSERT INTO cities (id, name, latitude, longitude) VALUES (%s, %s, 0, 0)",
                (city.id, city.name),
            )
        connection.execute(
            "INSERT INTO cities (id, name, latitude, longitude)"
            " VALUES ('legacy:nice', 'Nice', 0, 0)"
        )
        resolutions = [
            {"query": "Springfield", "city": {"id": SPRINGFIELD_MO.id}, "alternatives": []},
            {"query": "Springfield, IL", "city": {"id": SPRINGFIELD_IL.id}, "alternatives": []},
        ]
        connection.execute(
            "INSERT INTO collection_runs VALUES (%s, '{}', 2, '[]', %s, %s, %s)",
            (uuid7(), OBSERVED_AT, OBSERVED_AT, Jsonb(resolutions)),
        )

    upgrade_database(DATABASE_URL)

    assert {city.id: city.resolves_by_name for city in repository.known_cities()} == {
        TOKYO.id: True,
        SPRINGFIELD_MO.id: True,
        SPRINGFIELD_IL.id: False,
        LISBON.id: False,
        "legacy:nice": True,
    }


def test_concurrent_runs_storing_the_same_cities_in_any_order_both_succeed(repository):
    """Two runs write the same cities and readings, in opposite orders, at the same moment. Rows
    are written in key order, so one waits for the other instead of deadlocking."""
    cities = [
        City(f"geonames:{i}", f"City {i}", 0, 0, resolves_by_name=True) for i in range(1, 201)
    ]
    for attempt in range(5):
        observed_at = OBSERVED_AT + timedelta(minutes=15 * attempt)
        batches = [
            [reading(city, 10, 50, 3, observed_at) for city in cities],
            [reading(city, 11, 50, 3, observed_at) for city in reversed(cities)],
        ]
        start = threading.Barrier(len(batches))

        def save(batch: list, start: threading.Barrier) -> None:
            start.wait()
            repository.save_run(make_run(), batch)

        with ThreadPoolExecutor(len(batches)) as pool:
            for future in [pool.submit(save, batch, start) for batch in batches]:
                future.result()  # re-raises a deadlock, if there was one

    assert repository.list_readings(limit=1, offset=0).total == 200 * 5


def test_migrations_take_a_url_whose_password_has_a_percent_sign(repository):
    """`50%off`, percent-encoded in the URL as `50%25off`: Alembic's ini options would read the
    `%` as interpolation. (The test database trusts local connections: the password is ignored.)"""
    assert DATABASE_URL
    with_password = DATABASE_URL.replace("weather@", "weather:50%25off@", 1)

    downgrade_database(with_password, "0006")
    upgrade_database(with_password)

    repository.ping()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_the_database_refuses_a_value_that_is_not_a_number(repository, value):
    with pytest.raises(psycopg.errors.CheckViolation):
        repository.save_run(make_run(), [reading(TOKYO, value, 60, 3)])

    assert repository.latest_readings() == []


def test_migration_0008_deletes_readings_that_are_not_numbers(repository):
    assert DATABASE_URL
    repository.save_run(make_run(), [reading(TOKYO, 15, 60, 3)])
    downgrade_database(DATABASE_URL, "0007")
    with connect(DATABASE_URL) as connection:
        connection.execute(
            "INSERT INTO weather_readings (city_id, observed_at, temperature_c, humidity_percent,"
            " wind_speed_mps, run_id) SELECT city_id, observed_at - interval '1 hour', 'NaN', 60,"
            " 3, run_id FROM weather_readings"
        )

    upgrade_database(DATABASE_URL)

    assert [r.temperature_c for r in repository.list_readings(limit=10, offset=0).items] == [15]


def test_migration_0009_keeps_the_flag_only_for_a_city_asked_by_its_own_name(repository):
    """A run for "Spring" collected Springs and flagged it: "Springs" alone was never asked."""
    assert DATABASE_URL
    downgrade_database(DATABASE_URL, "0008")
    springs = ("geonames:1018725", "Springs")
    sao_paulo = ("geonames:3448439", "São Paulo")
    with connect(DATABASE_URL) as connection:
        for city_id, name in (springs, sao_paulo, (TOKYO.id, TOKYO.name)):
            connection.execute(
                "INSERT INTO cities (id, name, latitude, longitude, resolves_by_name)"
                " VALUES (%s, %s, 0, 0, true)",
                (city_id, name),
            )
        connection.execute(
            "INSERT INTO cities (id, name, latitude, longitude, resolves_by_name)"
            " VALUES ('legacy:nice', 'Nice', 0, 0, true)"
        )
        resolutions = [
            {"query": "Spring", "city": {"id": springs[0]}, "alternatives": []},
            {"query": "sao paulo", "city": {"id": sao_paulo[0]}, "alternatives": []},
        ]
        connection.execute(
            "INSERT INTO collection_runs VALUES (%s, '{}', 2, '[]', %s, %s, %s)",
            (uuid7(), OBSERVED_AT, OBSERVED_AT, Jsonb(resolutions)),
        )

    upgrade_database(DATABASE_URL)

    assert {city.id: city.resolves_by_name for city in repository.known_cities()} == {
        springs[0]: False,
        sao_paulo[0]: True,  # its own name, accents aside
        TOKYO.id: True,  # predefined
        "legacy:nice": True,
    }


def test_a_statement_past_its_time_limit_is_cancelled_and_reported_as_unavailable(monkeypatch):
    """`statement_timeout`, set on every connection: the server cancels a runaway query."""
    assert DATABASE_URL
    monkeypatch.setattr(repository_module, "STATEMENT_TIMEOUT_MS", 200)
    with create_pool(DATABASE_URL) as pool:
        repository = PostgresWeatherRepository(pool)

        with pytest.raises(DatabaseUnavailableError, match="statement timeout"):
            repository._read(lambda c: c.execute("SELECT pg_sleep(2)"))
        settings = repository._read(
            lambda c: c.execute("SELECT current_setting('lock_timeout') AS lock").fetchone()
        )

    assert settings == {"lock": "2s"}


def test_connections_find_a_vanished_server_through_tcp():
    kwargs = create_pool("postgresql://unused").kwargs

    assert (kwargs["keepalives"], kwargs["keepalives_idle"], kwargs["keepalives_count"]) == (
        1,
        10,
        3,
    )
    assert kwargs["tcp_user_timeout"] == 10_000


def test_migrations_take_a_postgres_scheme_url_as_the_api_does(repository):
    """libpq accepts `postgres://` as well as `postgresql://`; so must the migrations."""
    assert DATABASE_URL
    short_scheme = DATABASE_URL.replace("postgresql://", "postgres://", 1)

    downgrade_database(short_scheme, "0007")
    upgrade_database(short_scheme)

    repository.ping()


def test_stores_a_failure_reason_made_storable_from_text_postgres_refuses(repository):
    """NUL and a lone surrogate: PostgreSQL refuses both; `storable` leaves neither."""
    run = make_run([CityFailure("Lisbon", storable("upstream said \x00 and \ud800"))])

    repository.save_run(run, [])

    stored = repository.get_run(run.id)
    assert stored is not None
    assert stored.failures[0].reason == "upstream said \ufffd and \ufffd"


def test_the_server_ends_a_transaction_left_idle_and_frees_its_locks(monkeypatch):
    """A client cut off mid-transaction leaves its locks with the server: 15 s, not 2 hours."""
    assert DATABASE_URL
    monkeypatch.setattr(repository_module, "IDLE_IN_TRANSACTION_TIMEOUT_MS", 300)
    with create_pool(DATABASE_URL) as pool, pool.connection() as abandoned:
        abandoned.execute("SELECT pg_advisory_xact_lock(42)")  # then never heard from again
        time.sleep(1)

        with connect(DATABASE_URL) as other:
            (free,) = other.execute("SELECT pg_try_advisory_xact_lock(42)").fetchone()
        assert free is True
        with pytest.raises(psycopg.errors.IdleInTransactionSessionTimeout):
            abandoned.execute("SELECT 1")


def test_the_server_watches_for_a_vanished_client_as_the_client_does():
    assert DATABASE_URL
    with create_pool(DATABASE_URL) as pool, pool.connection() as connection:
        settings = {
            name: connection.execute(f"SHOW {name}").fetchone()[name]  # type: ignore[index]
            for name in (
                "idle_in_transaction_session_timeout",
                "tcp_keepalives_idle",
                "tcp_keepalives_interval",
                "tcp_keepalives_count",
                "tcp_user_timeout",
            )
        }

    assert settings == {
        "idle_in_transaction_session_timeout": "15s",
        "tcp_keepalives_idle": "10",
        "tcp_keepalives_interval": "5",
        "tcp_keepalives_count": "3",
        "tcp_user_timeout": "10000",
    }


def test_moving_a_legacy_city_waits_for_a_run_storing_it_meanwhile(repository):
    """Run B (its geocoder down) stores a reading under the legacy id while run A moves that
    city to its GeoNames id. A waits for B, then moves B's reading too: nothing fails, nothing
    is left behind under the legacy id."""
    assert DATABASE_URL
    legacy = City("legacy:lisbon", "Lisbon", 38.7, -9.1, "PT")
    earlier = OBSERVED_AT - timedelta(hours=2)
    repository.save_run(make_run(), [reading(legacy, 14, 70, 3, earlier)])
    run_b = make_run()
    with connect(DATABASE_URL) as b:  # run B, mid-transaction, as `save_run` writes
        b.execute(
            repository_module._INSERT_RUN,
            {
                "id": run_b.id,
                "requested_cities": [],
                "readings_collected": 1,
                "failures": Jsonb([]),
                "resolutions": Jsonb([]),
                "started_at": run_b.started_at,
                "finished_at": run_b.finished_at,
            },
        )
        b.execute(repository_module._UPSERT_CITY, {**asdict(legacy)})
        b_reading = reading(legacy, 16, 70, 3, OBSERVED_AT - timedelta(hours=1))
        b.execute(
            repository_module._UPSERT_READING,
            repository_module._reading_params(b_reading, run_b.id),
        )
        with ThreadPoolExecutor(1) as pool:
            run_a = pool.submit(
                repository.save_run,
                make_run(),
                [reading(LISBON, 15, 70, 3)],
                {LISBON.id: legacy.id},
            )
            time.sleep(0.5)  # A is waiting for B's lock on the legacy city
            assert not run_a.done()
            b.commit()
            run_a.result(timeout=5)

    assert repository.known_cities() == [LISBON]
    history = repository.list_readings(city_ids=[LISBON.id], limit=10, offset=0)
    assert [r.temperature_c for r in history.items] == [15, 16, 14]
