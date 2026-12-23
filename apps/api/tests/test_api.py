import inspect
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from uuid import uuid7

import pytest
from fastapi.testclient import TestClient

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
from tests.fakes import FakeGeocoder, FakeProvider, InMemoryRepository
from weather.api import app as app_module
from weather.api import dependencies, rate_limit
from weather.api.app import create_app, log_outgoing_calls
from weather.api.dependencies import get_clock, get_collector, get_geocoder, get_repository
from weather.api.problems import UPSTREAM_UNAVAILABLE
from weather.api.routes import weather as weather_routes
from weather.attribution import DATA_CREDIT
from weather.collect.collector import WeatherCollector
from weather.config import Settings
from weather.models import CityFailure, CollectionRun

# Requests are served 10 minutes after the fakes' observations: fresh, unless a test says otherwise.
NOW = OBSERVED_AT + timedelta(minutes=10)


@pytest.fixture
def repository() -> InMemoryRepository:
    return InMemoryRepository()


@pytest.fixture
def geocoder() -> FakeGeocoder:
    return FakeGeocoder(LISBON, SPRINGFIELD_MO, SPRINGFIELD_IL)


@pytest.fixture
def client(repository, geocoder) -> TestClient:
    provider = FakeProvider(
        [
            reading(NEW_YORK, 10, 80, 5),
            reading(TOKYO, 15, 60, 3),
            reading(LONDON, 12, 70, 4),
            reading(SPRINGFIELD_MO, 20, 50, 2),
            reading(SPRINGFIELD_IL, 18, 55, 6),
        ]
    )
    app = create_app()
    app.dependency_overrides[get_repository] = lambda: repository
    app.dependency_overrides[get_geocoder] = lambda: geocoder
    app.dependency_overrides[get_collector] = lambda: WeatherCollector(provider, geocoder)
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    # Not entered as a context manager, so the lifespan (and its database) never starts.
    return TestClient(app)


@pytest.fixture
def collected(client) -> None:
    client.post("/v1/collection-runs", json={"cities": ["New York", "Tokyo", "London"]})


def assert_problem(response, status: int) -> dict:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["status"] == status
    return body


class TestRuns:
    def test_creates_a_run(self, client, repository):
        response = client.post("/v1/collection-runs", json={"cities": ["Tokyo", "Xanadu Prime"]})

        assert response.status_code == 201
        run = response.json()
        assert response.headers["location"] == f"/v1/collection-runs/{run['id']}"
        assert run["status"] == "partial"
        assert run["readings_collected"] == 1
        assert run["failures"] == [{"city": "Xanadu Prime", "reason": "City not found"}]
        assert len(repository.runs) == 1

    def test_collects_the_predefined_cities_without_a_body(self, client):
        run = client.post("/v1/collection-runs").json()

        assert len(run["requested_cities"]) == 10

    @pytest.mark.parametrize(
        "body",
        [
            pytest.param({"cities": [""]}, id="blank name"),
            pytest.param({"cities": ["x"] * 26}, id="too many cities"),
            pytest.param({"cities": "Tokyo"}, id="not a list"),
        ],
    )
    def test_rejects_an_invalid_body(self, client, body):
        problem = assert_problem(client.post("/v1/collection-runs", json=body), 422)

        assert problem["invalid_params"][0]["location"].startswith("body.cities")

    def test_lists_runs_newest_first(self, client, repository):
        older = CollectionRun(uuid7(), ["Tokyo"], 1, [], OBSERVED_AT, OBSERVED_AT)
        newer_start = OBSERVED_AT + timedelta(hours=1)
        newer = CollectionRun(
            uuid7(), ["X"], 0, [CityFailure("X", "City not found")], newer_start, newer_start
        )
        repository.runs = {older.id: older, newer.id: newer}

        page = client.get("/v1/collection-runs", params={"limit": 1}).json()

        assert page["total"] == 2
        assert [run["id"] for run in page["items"]] == [str(newer.id)]
        assert page["items"][0]["status"] == "failed"

    def test_gets_a_run(self, client):
        run = client.post("/v1/collection-runs", json={"cities": ["Tokyo"]}).json()

        assert client.get(f"/v1/collection-runs/{run['id']}").json() == run

    def test_answers_404_for_an_unknown_run(self, client):
        problem = assert_problem(client.get(f"/v1/collection-runs/{uuid7()}"), 404)

        assert problem["title"] == "Not Found"


@pytest.mark.usefixtures("collected")
class TestWeather:
    def test_ranks_the_hottest_first_by_default(self, client):
        weather = client.get("/v1/weather").json()

        assert [(c["rank"], c["city"]) for c in weather] == [
            (1, "Tokyo"),
            (2, "London"),
            (3, "New York"),
        ]
        assert weather[0]["temperature_fahrenheit"] == 59.0
        assert weather[0]["wind_speed_mph"] == 6.7
        assert weather[0]["quality"] == {"status": "ok", "issues": []}

    def test_ranks_by_any_metric_and_order(self, client):
        weather = client.get(
            "/v1/weather", params={"sort_by": "humidity", "order": "asc", "limit": 2}
        ).json()

        assert [c["city"] for c in weather] == ["Tokyo", "London"]

    def test_filters_cities_in_any_case(self, client):
        weather = client.get("/v1/weather", params=[("city", "tokyo"), ("city", "LONDON")]).json()

        assert {c["city"] for c in weather} == {"Tokyo", "London"}

    def test_answers_404_for_a_chart_of_no_city(self, client):
        problem = assert_problem(
            client.get("/v1/weather/charts/temperature.png", params={"city": "Atlantis"}), 404
        )

        assert "check `city`" in problem["detail"]

    def test_rejects_an_unknown_metric(self, client):
        problem = assert_problem(client.get("/v1/weather", params={"sort_by": "pressure"}), 422)

        assert problem["invalid_params"][0]["location"] == "query.sort_by"

    def test_downloads_the_csv(self, client):
        response = client.get("/v1/weather.csv", params={"sort_by": "wind_speed"})

        assert response.headers["content-type"].startswith("text/csv")
        assert re.search(
            r'filename="weather-csv_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}'
            r'_wind-speed-ranked-desc_[a-z0-9]{6}\.csv"',
            response.headers["content-disposition"],
        )
        assert response.text.splitlines()[:2] == [
            "City,Temperature (C),Temperature (F),Humidity (%),Wind Speed (m/s),Wind Speed (mph),"
            "Valid At (UTC)",
            "New York,10.0,50.0,80,5.0,11.2,2026-12-22T12:00:00Z",
        ]

    @pytest.mark.parametrize("metric", ["temperature", "humidity", "wind_speed"])
    def test_renders_a_chart_as_an_image(self, client, metric):
        response = client.get(f"/v1/weather/charts/{metric}.png")

        assert response.headers["content-type"] == "image/png"
        assert response.content.startswith(b"\x89PNG")
        assert "weather-chart_" in response.headers["content-disposition"]

    def test_renders_a_chart_as_a_scalable_plot(self, client):
        response = client.get("/v1/weather/charts/humidity.svg")

        assert response.headers["content-type"] == "image/svg+xml"
        assert b"<svg" in response.content

    def test_draws_a_chart_for_a_light_page(self, client):
        dark = client.get("/v1/weather/charts/humidity.svg").content
        light = client.get("/v1/weather/charts/humidity.svg?theme=light").content

        # The background of the figure: night blue by default, white for a light page.
        assert b"fill: #0c1020" in dark
        assert b"fill: #ffffff" in light
        assert b"fill: #ffffff" not in dark

    def test_rejects_an_unknown_chart_format(self, client):
        assert_problem(client.get("/v1/weather/charts/humidity.gif"), 422)


class TestWeatherBeforeAnyRun:
    def test_lists_nothing(self, client):
        assert client.get("/v1/weather").json() == []

    def test_answers_404_for_a_chart(self, client):
        assert_problem(client.get("/v1/weather/charts/temperature.png"), 404)


@pytest.mark.usefixtures("collected")
def test_lists_the_reading_history(client):
    page = client.get("/v1/readings", params={"city": "tokyo"}).json()

    assert page["total"] == 1
    assert page["items"][0]["city"] == "Tokyo"
    assert page["items"][0]["temperature_fahrenheit"] == 59.0
    several = client.get("/v1/readings", params=[("city", "Tokyo"), ("city", "London")]).json()
    assert several["total"] == 2


def test_lists_every_known_city_marking_the_predefined_ones(client, repository):
    repository.save_run(
        CollectionRun(uuid7(), ["Lisbon", "Tokyo"], 2, [], OBSERVED_AT, OBSERVED_AT),
        [reading(LISBON, 14, 75, 3), reading(TOKYO, 15, 60, 3)],
    )

    cities = client.get("/v1/cities").json()

    assert len(cities) == 11
    assert [c["name"] for c in cities] == sorted(c["name"] for c in cities)
    by_name = {c["name"]: c for c in cities}
    assert by_name["Lisbon"]["predefined"] is False
    assert by_name["Tokyo"]["predefined"] is True
    assert by_name["Moscow"]["predefined"] is True


def test_lists_the_predefined_cities(client):
    cities = client.get("/v1/predefined-cities").json()

    assert len(cities) == 10
    assert cities[0] == {
        "id": "geonames:5128581",
        "name": "New York",
        "display_name": "New York",
        "region": "New York",
        "country": "United States",
        "country_code": "US",
        "latitude": 40.7128,
        "longitude": -74.006,
    }


def test_finds_locations(client):
    assert client.get("/v1/locations", params={"name": "lisbon"}).json() == [
        {
            "id": "geonames:2267057",
            "name": "Lisbon",
            "display_name": "Lisbon",
            "region": "Lisbon District",
            "country": "Portugal",
            "country_code": "PT",
            "latitude": 38.71667,
            "longitude": -9.13333,
        }
    ]


class TestFreshness:
    """A reading's age is judged when it is served, not when it was collected."""

    def test_an_old_reading_is_served_as_stale_with_its_age(self, client, repository):
        five_hours_ago = NOW - timedelta(hours=5)
        repository.save_run(
            CollectionRun(uuid7(), ["Lisbon"], 1, [], five_hours_ago, five_hours_ago),
            [reading(LISBON, 14, 75, 3, observed_at=five_hours_ago)],
        )
        client.post("/v1/collection-runs", json={"cities": ["Tokyo"]})

        weather = {r["city"]: r for r in client.get("/v1/weather").json()}
        history = client.get("/v1/readings", params={"city": "Lisbon"}).json()["items"]

        # Checked at collection, it looked right; served now, it is five hours old.
        assert weather["Lisbon"]["quality"]["status"] == "ok"
        assert weather["Lisbon"]["freshness"] == {"status": "stale", "age_minutes": 300}
        assert weather["Tokyo"]["freshness"] == {"status": "fresh", "age_minutes": 10}
        assert history[0]["freshness"]["status"] == "stale"

    def test_a_ranking_can_keep_only_recent_readings(self, client, repository):
        five_hours_ago = NOW - timedelta(hours=5)
        repository.save_run(
            CollectionRun(uuid7(), ["Lisbon"], 1, [], five_hours_ago, five_hours_ago),
            [reading(LISBON, 40, 75, 3, observed_at=five_hours_ago)],
        )
        client.post("/v1/collection-runs", json={"cities": ["Tokyo", "London"]})

        everything = client.get("/v1/weather").json()
        recent = client.get("/v1/weather", params={"max_age_minutes": 180}).json()
        csv = client.get("/v1/weather.csv", params={"max_age_minutes": 180}).text

        assert [r["city"] for r in everything] == ["Lisbon", "Tokyo", "London"]
        assert [(r["rank"], r["city"]) for r in recent] == [(1, "Tokyo"), (2, "London")]
        assert "Lisbon" not in csv

    def test_the_csv_says_when_each_row_is_valid(self, client, repository):
        five_hours_ago = NOW - timedelta(hours=5)
        lisbon = replace(LISBON, resolves_by_name=True)  # collected as "Lisbon"
        repository.save_run(
            CollectionRun(uuid7(), ["Lisbon"], 1, [], five_hours_ago, five_hours_ago),
            [reading(lisbon, 14, 75, 3, observed_at=five_hours_ago)],
        )
        client.post("/v1/collection-runs", json={"cities": ["Tokyo"]})

        rows = client.get("/v1/weather.csv").text.splitlines()

        assert rows[0].endswith(",Valid At (UTC)")
        assert rows[1:] == [
            "Tokyo,15.0,59.0,60,3.0,6.7,2026-12-22T12:00:00Z",
            "Lisbon,14.0,57.2,75,3.0,6.7,2026-12-22T07:10:00Z",
        ]


class TestNamesakes:
    """Two cities with one name: each collected, stored and served as itself."""

    def test_a_run_says_which_place_it_collected_and_the_alternatives(self, client):
        run = client.post("/v1/collection-runs", json={"cities": ["Springfield"]}).json()

        (resolution,) = run["resolutions"]
        assert resolution["query"] == "Springfield"
        assert resolution["city"]["id"] == SPRINGFIELD_MO.id
        assert resolution["city"]["region"] == "Missouri"
        assert [a["region"] for a in resolution["alternatives"]] == ["Illinois"]

    def test_a_place_found_by_a_prefix_says_so_and_is_never_named_bare(self, client):
        """Open-Meteo matches "Spri" by prefix; the place is Springfield, not a "Spri"."""
        prefix = client.post("/v1/collection-runs", json={"cities": ["Spri"]}).json()
        searched = client.get("/v1/locations", params={"name": "Spri"}).json()

        (resolution,) = prefix["resolutions"]
        assert resolution["name_matches_query"] is False
        assert resolution["city"]["display_name"] == "Springfield (Missouri, United States)"
        assert searched[0]["display_name"] == "Springfield (Missouri, United States)"
        # Once "springfield" itself found it, its name alone does.
        exact = client.post("/v1/collection-runs", json={"cities": ["springfield"]}).json()
        assert exact["resolutions"][0]["name_matches_query"] is True
        assert exact["resolutions"][0]["city"]["display_name"] == "Springfield"

    def test_a_qualifier_collects_the_other_namesake(self, client):
        for qualified in ("Springfield, Illinois", "Springfield, IL"):
            run = client.post("/v1/collection-runs", json={"cities": [qualified]}).json()
            assert run["resolutions"][0]["city"]["id"] == SPRINGFIELD_IL.id

    def test_a_qualifier_that_fits_no_namesake_says_what_exists(self, client):
        run = client.post("/v1/collection-runs", json={"cities": ["Springfield, TX"]}).json()

        assert run["failures"] == [
            {
                "city": "Springfield, TX",
                "reason": "No Springfield in TX",
            }
        ]

    def test_namesakes_coexist_and_a_name_filter_matches_both(self, client):
        client.post(
            "/v1/collection-runs", json={"cities": ["Springfield", "Springfield, Illinois"]}
        )

        weather = client.get("/v1/weather", params={"city": "springfield"}).json()
        assert {(r["city_id"], r["region"]) for r in weather} == {
            (SPRINGFIELD_MO.id, "Missouri"),
            (SPRINGFIELD_IL.id, "Illinois"),
        }
        cities = [c for c in client.get("/v1/cities").json() if c["name"] == "Springfield"]
        assert [c["region"] for c in cities] == ["Illinois", "Missouri"]

    def test_a_city_id_filter_picks_one_namesake(self, client):
        client.post(
            "/v1/collection-runs", json={"cities": ["Springfield", "Springfield, Illinois"]}
        )

        weather = client.get("/v1/weather", params={"city_id": SPRINGFIELD_IL.id}).json()
        readings = client.get("/v1/readings", params={"city_id": SPRINGFIELD_IL.id}).json()

        assert [r["temperature_celsius"] for r in weather] == [18]
        assert [r["region"] for r in readings["items"]] == ["Illinois"]

    def test_the_csv_tells_namesakes_apart(self, client):
        client.post(
            "/v1/collection-runs", json={"cities": ["Springfield", "Springfield, Illinois"]}
        )

        csv = client.get("/v1/weather.csv").text

        assert '"Springfield (Missouri, United States)",20.0' in csv
        assert '"Springfield (Illinois, United States)",18.0' in csv


class TestDisplayNames:
    """Every answer, the CSV and the charts name a city by one rule (`weather.models.CityNames`)."""

    def test_a_city_found_through_a_qualifier_is_qualified_everywhere(self, client):
        run = client.post("/v1/collection-runs", json={"cities": ["Springfield, IL"]}).json()

        qualified = "Springfield (Illinois, United States)"
        assert run["resolutions"][0]["city"]["display_name"] == qualified
        assert client.get("/v1/weather").json()[0]["display_name"] == qualified
        assert client.get("/v1/readings").json()["items"][0]["display_name"] == qualified
        assert client.get("/v1/weather.csv").text.splitlines()[1].startswith(f'"{qualified}"')
        assert qualified.encode() in client.get("/v1/weather/charts/temperature.svg").content
        cities = {c["id"]: c["display_name"] for c in client.get("/v1/cities").json()}
        assert cities[SPRINGFIELD_IL.id] == qualified

    def test_a_city_its_name_alone_found_keeps_its_name_until_a_namesake_is_known(self, client):
        client.post("/v1/collection-runs", json={"cities": ["Springfield"]})
        alone = client.get("/v1/weather", params={"city_id": SPRINGFIELD_MO.id}).json()

        run = client.post("/v1/collection-runs", json={"cities": ["Springfield, IL"]}).json()
        both = client.get("/v1/weather", params={"city_id": SPRINGFIELD_MO.id}).json()

        assert alone[0]["display_name"] == "Springfield"
        assert both[0]["display_name"] == "Springfield (Missouri, United States)"
        # Even filtered to one city, the name says which: it is judged among every known city.
        assert run["resolutions"][0]["city"]["display_name"] == (
            "Springfield (Illinois, United States)"
        )

    def test_alternatives_are_named_among_themselves(self, client):
        run = client.post("/v1/collection-runs", json={"cities": ["Springfield"]}).json()

        (alternative,) = run["resolutions"][0]["alternatives"]
        assert alternative["display_name"] == "Springfield (Illinois, United States)"

    def test_a_search_names_its_places_as_a_run_would(self, client):
        places = client.get("/v1/locations", params={"name": "Springfield"}).json()
        lisbon = client.get("/v1/locations", params={"name": "Lisbon"}).json()
        qualified = client.get("/v1/locations", params={"name": "Lisbon, PT"}).json()

        assert [p["display_name"] for p in places] == [
            "Springfield (Missouri, United States)",
            "Springfield (Illinois, United States)",
        ]
        assert [p["display_name"] for p in lisbon] == ["Lisbon"]
        assert [p["display_name"] for p in qualified] == ["Lisbon (Lisbon District, Portugal)"]


@pytest.mark.parametrize("name", ["x", "x, US", " , Illinois"])
def test_a_name_shorter_than_open_meteo_searches_is_refused_before_any_call(client, geocoder, name):
    search = client.get("/v1/locations", params={"name": name})
    run = client.post("/v1/collection-runs", json={"cities": [name]})

    assert_problem(search, 422)
    assert_problem(run, 422)
    assert geocoder.searches == 0


def test_a_collection_with_a_field_it_does_not_have_is_refused_not_run(
    client, repository, geocoder
):
    # `city` for `cities`: collecting the 10 predefined cities instead would hide the mistake.
    problem = assert_problem(client.post("/v1/collection-runs", json={"city": ["Lisbon"]}), 422)

    assert [param["location"] for param in problem["invalid_params"]] == ["body.city"]
    assert client.get("/v1/collection-runs").json()["total"] == 0
    assert geocoder.searches == 0


def test_finds_locations_narrowed_by_a_qualifier(client):
    places = client.get("/v1/locations", params={"name": "Springfield, IL"}).json()

    assert [place["id"] for place in places] == [SPRINGFIELD_IL.id]


def test_answers_502_when_the_geocoder_is_down(client, geocoder):
    geocoder._down = True

    problem = assert_problem(client.get("/v1/locations", params={"name": "Lisbon"}), 502)

    assert problem["detail"] == UPSTREAM_UNAVAILABLE


def test_reports_health(client, repository):
    assert client.get("/health").json() == {"status": "ok", "database": "ok"}

    repository.healthy = False
    assert_problem(client.get("/health"), 503)


def test_redirects_the_root_to_the_docs(client):
    response = client.get("/", follow_redirects=False)

    assert response.headers["location"] == "/docs"


def test_serves_the_scalar_reference(client):
    response = client.get("/docs")

    assert response.status_code == 200
    assert "@scalar/api-reference" in response.text
    assert client.get("/redoc").status_code == 404


def test_the_openapi_document_names_the_server_it_was_asked_from(client):
    """So copied examples (curl, Postman, Insomnia) carry a full address on any port."""
    response = client.get("/openapi.json", headers={"Host": "localhost:8001"})

    assert response.status_code == 200
    document = response.json()
    assert document["servers"] == [{"url": "http://localhost:8001", "description": "This server"}]
    assert "/v1/collection-runs" in document["paths"]


def test_allows_browser_apps_on_other_origins(client):
    response = client.options(
        "/v1/collection-runs",
        headers={"Origin": "https://example.com", "Access-Control-Request-Method": "POST"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"


def test_serves_a_suspect_reading_with_its_issues(client, repository):
    suspect = replace(reading(TOKYO, 15, 140, 3), issues=("Humidity 140 % is implausible",))
    repository.save_run(
        CollectionRun(uuid7(), ["Tokyo"], 1, [], OBSERVED_AT, OBSERVED_AT), [suspect]
    )

    (item,) = client.get("/v1/weather").json()

    assert item["humidity_percent"] == 140
    assert item["quality"] == {"status": "suspect", "issues": ["Humidity 140 % is implausible"]}


@pytest.mark.usefixtures("collected")
class TestUnits:
    def test_the_csv_keeps_the_exercise_columns_by_default(self, client):
        header = client.get("/v1/weather.csv").text.splitlines()[0]

        assert header == (
            "City,Temperature (C),Temperature (F),Humidity (%),Wind Speed (m/s),Wind Speed (mph),"
            "Valid At (UTC)"
        )

    def test_the_csv_keeps_only_the_units_asked_for(self, client):
        response = client.get("/v1/weather.csv?temperature_unit=fahrenheit&wind_speed_unit=ms")

        assert response.text.splitlines()[0] == (
            "City,Temperature (F),Humidity (%),Wind Speed (m/s),Valid At (UTC)"
        )

    def test_a_chart_is_drawn_in_the_unit_asked_for(self, client):
        fahrenheit = client.get("/v1/weather/charts/temperature.svg?temperature_unit=fahrenheit")
        celsius = client.get("/v1/weather/charts/temperature.svg")

        assert b"Temperature (F) by city" in fahrenheit.content
        assert b"Temperature (C) by city" in celsius.content

    def test_rejects_an_unknown_unit(self, client):
        assert_problem(client.get("/v1/weather.csv?temperature_unit=kelvin"), 422)


@contextmanager
def unconfigured_logging() -> Iterator[None]:
    """The logging of a fresh process: no root handler, levels unset. Entered inside the test,
    since pytest adds its own root handler to every test phase."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    loggers = [logging.getLogger(name) for name in ("weather", "connector_sdk")]
    levels = [logger.level for logger in loggers]
    root.handlers.clear()
    for logger in loggers:
        logger.setLevel(logging.NOTSET)
    try:
        yield
    finally:
        root.handlers[:] = handlers
        root.setLevel(level)
        for logger, logger_level in zip(loggers, levels, strict=True):
            logger.setLevel(logger_level)


def test_the_server_logs_every_call_attempt_to_open_meteo():
    with unconfigured_logging():
        # Without this, Python drops the SDK's INFO lines: nothing configures the root logger.
        log_outgoing_calls()

        assert logging.getLogger("connector_sdk.http").isEnabledFor(logging.INFO)
        assert logging.getLogger("weather.cli").isEnabledFor(logging.INFO)


def test_leaves_a_logging_configured_elsewhere_alone():
    with unconfigured_logging():
        logging.basicConfig(level=logging.WARNING)  # a --log-config, say

        log_outgoing_calls()

        assert not logging.getLogger("connector_sdk.http").isEnabledFor(logging.INFO)
        assert logging.getLogger("weather").level == logging.NOTSET


def test_closes_open_meteo_and_the_database_at_shutdown(monkeypatch):
    closed: list[str] = []

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            closed.append("open-meteo")

    @contextmanager
    def pool(url):
        yield None
        closed.append("database")

    monkeypatch.setattr(app_module, "open_meteo_client", lambda *_: Client())
    monkeypatch.setattr(app_module, "open_pool", pool)
    app = create_app(Settings(_env_file=None, database_url="postgresql://unused/none"))

    with TestClient(app):
        assert closed == []

    assert sorted(closed) == ["database", "open-meteo"]


def test_dependencies_that_do_no_io_skip_the_thread_pool():
    """FastAPI runs a `def` dependency in its thread pool; these only read state or the clock."""
    no_io = [
        dependencies.get_repository,
        dependencies.get_collector,
        dependencies.get_geocoder,
        dependencies.get_clock,
        rate_limit.collection_run_limiter,
        rate_limit.location_search_limiter,
        weather_routes.units_query,
        weather_routes.ranking_filter,
    ]
    assert all(inspect.iscoroutinefunction(dependency) for dependency in no_io)
    # It queries the database: it must not block the event loop.
    assert not inspect.iscoroutinefunction(dependencies.get_city_names)


@pytest.mark.usefixtures("collected")
@pytest.mark.parametrize(
    "path",
    [
        "/v1/weather",
        "/v1/weather.csv",
        "/v1/weather/charts/temperature.svg",
        "/v1/readings",
        "/v1/locations?name=Lisbon",
        "/v1/cities",
        "/v1/predefined-cities",
        "/v1/collection-runs",
        "HEAD /v1/locations?name=Lisbon",
        "POST /v1/collection-runs",
    ],
)
def test_every_answer_carrying_the_data_credits_it_and_links_its_licence(client, path):
    method, _, url = path.rpartition(" ")
    response = client.request(method or "GET", url)

    link = response.headers["link"]
    assert '<https://creativecommons.org/licenses/by/4.0/>; rel="license"' in link
    assert '<https://open-meteo.com/>; rel="via"' in link
    assert '<https://www.geonames.org/>; rel="via"' in link


@pytest.mark.usefixtures("collected")
def test_the_chart_prints_the_credit_and_the_csv_keeps_only_the_exercise_rows(client):
    svg = client.get("/v1/weather/charts/temperature.svg").text
    csv = client.get("/v1/weather.csv").text.splitlines()

    assert "Weather data: Open-Meteo.com · Locations: GeoNames · CC BY 4.0" in svg
    assert csv[0].startswith("City,Temperature (C)")
    assert len(csv) == 4  # the header and the three cities: no credit row for readers to trip on


def test_the_reference_credits_the_data():
    description = create_app().openapi()["info"]["description"]

    assert DATA_CREDIT in description
    assert "{credit}" not in description


@pytest.mark.parametrize(
    "text", ["ab\x00cd", "Lis\nbon", "Tab\tby", "ab\x7fcd", "Lisbon\n", "\tParis"]
)
def test_a_control_character_in_a_name_is_refused_before_anything_is_done(
    client, geocoder, repository, text
):
    run = client.post("/v1/collection-runs", json={"cities": [text]})
    search = client.get("/v1/locations", params={"name": text})
    weather = client.get("/v1/weather", params={"city": text})
    readings = client.get("/v1/readings", params={"city_id": text})

    for response in (run, search, weather, readings):
        assert_problem(response, 422)
    assert geocoder.searches == 0
    assert repository.runs == {}


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/v1/readings", {"offset": 2**63}),
        ("/v1/collection-runs", {"offset": 2**63}),
        ("/v1/weather", {"max_age_minutes": 1_500_000_000}),
        ("/v1/weather.csv", {"max_age_minutes": 1_500_000_000}),
        ("/v1/weather/charts/temperature.png", {"max_age_minutes": 1_500_000_000}),
    ],
)
def test_a_number_past_what_the_api_can_use_is_refused(client, path, params):
    """Not a 500 from the database (OFFSET is a bigint) or from Python (timedelta overflows)."""
    assert_problem(client.get(path, params=params), 422)


def test_a_reading_stamped_in_the_far_future_never_hides_the_current_one(client, repository):
    """A source's bad clock stamped one reading in 2100. It is kept and flagged, as any doubtful
    value is, but the correct reading after it is the one served as the latest."""
    far_future = replace(
        reading(TOKYO, 40, 10, 9, observed_at=OBSERVED_AT.replace(year=2100)),
        issues=("Valid at 2100-12-22 12:00 UTC: in the future",),
    )
    run = CollectionRun(uuid7(), ["Tokyo"], 1, [], OBSERVED_AT, OBSERVED_AT)
    repository.save_run(run, [far_future])
    repository.save_run(run, [reading(TOKYO, 15, 60, 3)])

    (latest,) = client.get("/v1/weather").json()
    history = client.get("/v1/readings", params={"city": "Tokyo"}).json()["items"]

    assert latest["temperature_celsius"] == 15
    assert history[0]["temperature_celsius"] == 40
    assert history[0]["quality"]["status"] == "suspect"
    assert history[0]["freshness"]["status"] == "stale"


def test_a_lone_surrogate_in_a_name_is_refused(client, geocoder):
    # Escaped in the JSON, as a client would send it: Python cannot encode it in UTF-8 itself.
    body = b'{"cities": ["Lis\\ud800bon"]}'
    response = client.post(
        "/v1/collection-runs", content=body, headers={"Content-Type": "application/json"}
    )

    assert_problem(response, 422)
    assert geocoder.searches == 0


def test_a_search_lists_first_what_a_run_would_collect_whatever_the_limit(repository):
    """ "Spring": Open-Meteo lists Springs (South Africa) first, a run collects Spring (Texas)."""
    from tests.test_collector import SPRING_TX, SPRINGS_ZA  # noqa: PLC0415 - live-shaped places

    geocoder = FakeGeocoder(SPRINGS_ZA, SPRING_TX)
    app = create_app()
    app.dependency_overrides[get_repository] = lambda: repository
    app.dependency_overrides[get_geocoder] = lambda: geocoder

    (only,) = TestClient(app).get("/v1/locations", params={"name": "Spring", "limit": 1}).json()

    assert only["id"] == SPRING_TX.id
