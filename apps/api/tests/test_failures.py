"""How the API answers when what it depends on fails: the database, Open-Meteo, or its own code."""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from uuid import uuid7

import pytest
from connector_sdk import (
    InvalidRequestError,
    QuotaExhaustedError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from fastapi import APIRouter
from fastapi.testclient import TestClient

from tests.conftest import LISBON, OBSERVED_AT, TOKYO, reading
from tests.fakes import FakeGeocoder, FakeProvider, InMemoryRepository
from weather.api.app import create_app
from weather.api.bulkhead import CHART_THREADS, OPEN_METEO_THREADS
from weather.api.dependencies import get_collector, get_geocoder, get_repository
from weather.api.problems import DATABASE_UNAVAILABLE, UPSTREAM_UNAVAILABLE
from weather.api.routes import collection_runs as collection_runs_routes
from weather.api.routes import weather as weather_routes
from weather.collect.collector import WeatherCollector
from weather.config import Settings
from weather.errors import RunOutcomeUnknownError
from weather.export import charts as weather_charts
from weather.models import City, CollectionRun

ORIGIN = {"Origin": "https://weather.example"}


class Stack:
    """The app over fakes, every one of them reachable from the test."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.repository = InMemoryRepository()
        self.provider = FakeProvider([reading(TOKYO, 15, 60, 3)])
        self.geocoder = FakeGeocoder(LISBON)
        self.app = create_app(settings)
        self.app.dependency_overrides[get_repository] = lambda: self.repository
        self.app.dependency_overrides[get_geocoder] = lambda: self.geocoder
        self.app.dependency_overrides[get_collector] = lambda: WeatherCollector(
            self.provider, self.geocoder, known_cities=self.repository.known_cities
        )
        # A 500 is answered, then Starlette re-raises the error for the server to log: here, the
        # test client would raise it instead of returning the answer.
        self.client = TestClient(self.app, raise_server_exceptions=False)


def assert_hardened(response) -> None:
    """The headers every answer carries, whatever produced it."""
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert response.headers["access-control-allow-origin"] == "*"


class TestDatabaseDown:
    @pytest.mark.parametrize(
        "path",
        [
            "/v1/weather",
            "/v1/weather.csv",
            "/v1/weather/charts/temperature.png",
            "/v1/readings",
            "/v1/cities",
            "/v1/predefined-cities",
            "/v1/collection-runs",
            "/health",
        ],
    )
    def test_every_read_answers_503_with_the_usual_headers(self, path):
        stack = Stack()
        stack.repository.healthy = False

        response = stack.client.get(path, headers=ORIGIN)

        assert response.status_code == 503
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["detail"] == DATABASE_UNAVAILABLE
        assert_hardened(response)

    def test_a_collection_is_refused_before_open_meteo_is_called(self):
        stack = Stack()
        stack.repository.healthy = False

        response = stack.client.post("/v1/collection-runs", json={"cities": ["Lisbon"]})

        assert response.status_code == 503
        assert (stack.geocoder.searches, stack.provider.calls) == (0, 0)

    def test_a_refused_collection_takes_no_slot_of_the_rate_limit(self):
        stack = Stack(Settings(collection_runs_per_minute=1))
        stack.repository.healthy = False
        assert stack.client.post("/v1/collection-runs").status_code == 503

        stack.repository.healthy = True
        assert stack.client.post("/v1/collection-runs").status_code == 201

    def test_the_answer_never_shows_the_driver_s_text(self, caplog):
        stack = Stack()
        stack.repository.healthy = False

        with caplog.at_level(logging.WARNING, logger="weather"):
            response = stack.client.get("/v1/weather")

        assert "connection refused" not in response.text
        assert "connection refused" in caplog.text


class TestUnexpectedError:
    @pytest.fixture
    def stack(self) -> Stack:
        stack = Stack()
        router = APIRouter()

        @router.get("/v1/boom")
        def boom() -> None:
            raise RuntimeError("a bug")

        stack.app.include_router(router)
        return stack

    def test_a_500_carries_the_security_headers_and_cors(self, stack):
        response = stack.client.get("/v1/boom", headers=ORIGIN)

        assert response.status_code == 500
        assert response.json()["detail"] == "Something went wrong on our side."
        assert_hardened(response)

    def test_a_500_is_left_to_the_server_to_log_once(self, stack, caplog):
        # Starlette re-raises the error after answering, and uvicorn logs it with its traceback:
        # a log line here too would report every bug twice.
        with caplog.at_level(logging.DEBUG):
            stack.client.get("/v1/boom")

        assert [r for r in caplog.records if r.name.startswith("weather")] == []


class TestOpenMeteoFails:
    @pytest.mark.parametrize(
        ("error", "status"),
        [
            (UpstreamUnavailableError("Could not reach geocoding-api.open-meteo.com"), 502),
            (UpstreamRejectedError("geocoding-api.open-meteo.com/v1/search: 400", status=400), 502),
        ],
    )
    def test_the_detail_says_what_kind_of_failure_never_what_open_meteo_said(self, error, status):
        stack = Stack()
        error.body_excerpt = '{"reason": "secret=abc in your query"}'
        stack.geocoder.error = error

        response = stack.client.get("/v1/locations", params={"name": "Lisbon"})

        assert response.status_code == status
        detail = response.json()["detail"]
        assert "open-meteo.com" not in detail
        assert "secret" not in response.text
        assert detail.startswith("Open-Meteo")

    def test_an_unreachable_geocoder_is_a_bad_gateway(self):
        stack = Stack()
        stack.geocoder.error = UpstreamUnavailableError("timed out")

        response = stack.client.get("/v1/locations", params={"name": "Lisbon"})

        assert (response.status_code, response.json()["detail"]) == (502, UPSTREAM_UNAVAILABLE)

    def test_a_spent_quota_is_unavailable_with_when_to_retry(self):
        stack = Stack()
        error = QuotaExhaustedError("Quota of 599 calls per minute spent")
        error.retry_after_seconds = 41.2  # type: ignore[attr-defined]
        stack.geocoder.error = error

        response = stack.client.get("/v1/locations", params={"name": "Lisbon"}, headers=ORIGIN)

        assert response.status_code == 503
        assert response.headers["retry-after"] == "42"
        assert "42 s" in response.json()["detail"]
        assert "retry-after" in response.headers["access-control-expose-headers"].lower()

    def test_a_spent_quota_without_a_known_wait_has_no_retry_after(self):
        stack = Stack()
        stack.geocoder.error = QuotaExhaustedError("A call weighing 700 exceeds the whole quota")

        response = stack.client.get("/v1/locations", params={"name": "Lisbon"})

        assert response.status_code == 503
        assert "retry-after" not in response.headers

    def test_a_request_this_server_could_not_build_is_its_own_bug(self):
        stack = Stack()
        stack.geocoder.error = InvalidRequestError("Invalid URL")

        response = stack.client.get("/v1/locations", params={"name": "Lisbon"})

        assert response.status_code == 500


class TestRateLimitedRequests:
    def test_invalid_collections_take_no_slot(self):
        stack = Stack(Settings(collection_runs_per_minute=1))

        for _ in range(13):
            response = stack.client.post("/v1/collection-runs", json={"cities": [""]})
            assert response.status_code == 422

        assert stack.client.post("/v1/collection-runs").status_code == 201
        assert stack.client.post("/v1/collection-runs").status_code == 429

    def test_invalid_searches_take_no_slot(self):
        stack = Stack(Settings(location_searches_per_minute=1))

        for _ in range(5):
            assert stack.client.get("/v1/locations", params={"name": "x"}).status_code == 422

        assert stack.client.get("/v1/locations", params={"name": "Lisbon"}).status_code == 200

    def test_a_head_search_calls_nothing_and_takes_no_slot(self):
        stack = Stack(Settings(location_searches_per_minute=1))

        head = stack.client.head("/v1/locations", params={"name": "Lisbon"})

        assert head.status_code == 200
        assert head.headers["content-type"] == "application/json"
        # Only the search itself could tell the length (RFC 9110, section 9.3.2).
        assert "content-length" not in head.headers
        assert stack.geocoder.searches == 0
        assert stack.client.get("/v1/locations", params={"name": "Lisbon"}).status_code == 200
        assert stack.geocoder.searches == 1

    def test_a_head_search_answers_what_a_get_would_now(self):
        stack = Stack(Settings(location_searches_per_minute=1))
        assert stack.client.get("/v1/locations", params={"name": "Lisbon"}).status_code == 200

        assert stack.client.head("/v1/locations", params={"name": "Lisbon"}).status_code == 429
        assert stack.client.head("/v1/locations", params={"name": "x"}).status_code == 422
        assert stack.geocoder.searches == 1


def test_a_stored_run_is_answered_201_even_if_the_database_then_fails():
    """Once the run is committed, the answer needs nothing more from the database: a failure
    right after the commit cannot turn a stored run into an error."""

    class FailsAfterSaving(InMemoryRepository):
        def save_run(self, run, readings, supersedes=None):
            super().save_run(run, readings, supersedes)
            self.healthy = False

    stack = Stack()
    stack.repository = FailsAfterSaving()

    response = stack.client.post("/v1/collection-runs", json={"cities": ["Tokyo"]})

    assert response.status_code == 201
    assert response.json()["resolutions"][0]["city"]["display_name"] == "Tokyo"
    assert len(stack.repository.runs) == 1


def test_a_hung_open_meteo_never_takes_the_threads_of_other_routes():
    """45 collections stuck waiting on Open-Meteo, more than AnyIO's 40 shared worker threads:
    `/health` and the reads of our own data still answer at once."""
    release = threading.Event()
    entered = threading.Semaphore(0)

    class Hung(FakeProvider):
        def fetch_current(self, cities):
            entered.release()
            release.wait(30)
            return super().fetch_current(cities)

    stack = Stack(Settings(collection_runs_per_minute=1000))
    stack.provider = Hung([reading(TOKYO, 15, 60, 3)])
    # One event loop for every request, as under uvicorn (a TestClient used without `with` gives
    # each request a loop, and so a pool of 40 threads, of its own). No lifespan: no database.
    stack.app.router.lifespan_context = no_lifespan
    client = TestClient(stack.app).__enter__()
    stuck = ThreadPoolExecutor(45)
    try:
        for _ in range(45):
            stuck.submit(client.post, "/v1/collection-runs", json={"cities": ["Tokyo"]})
        for _ in range(OPEN_METEO_THREADS):  # every Open-Meteo thread is taken
            assert entered.acquire(timeout=5)

        answers = ThreadPoolExecutor(2)
        health = answers.submit(client.get, "/health")
        weather = answers.submit(client.get, "/v1/weather")

        assert health.result(timeout=3).status_code == 200
        assert weather.result(timeout=3).status_code == 200
    finally:
        release.set()
        stuck.shutdown(wait=True)
        client.__exit__(None, None, None)


@asynccontextmanager
async def no_lifespan(app):
    yield


def test_a_burst_of_charts_never_takes_the_threads_of_other_routes(monkeypatch):
    """45 charts stuck drawing, more than AnyIO's 40 shared threads: `/health` still answers."""
    release = threading.Event()
    drawing = threading.Semaphore(0)

    def slow_chart(*args, **kwargs) -> bytes:
        drawing.release()
        release.wait(30)
        return b"\x89PNG"

    monkeypatch.setattr(weather_charts, "render_weather_chart", slow_chart)
    stack = Stack()
    stack.repository.save_run(
        CollectionRun(uuid7(), ["Tokyo"], 1, [], OBSERVED_AT, OBSERVED_AT),
        [reading(TOKYO, 15, 60, 3)],
    )
    stack.app.router.lifespan_context = no_lifespan
    client = TestClient(stack.app).__enter__()
    stuck = ThreadPoolExecutor(45)
    try:
        for _ in range(45):
            stuck.submit(client.get, "/v1/weather/charts/temperature.png")
        for _ in range(CHART_THREADS):  # every chart thread is drawing
            assert drawing.acquire(timeout=5)

        health = ThreadPoolExecutor(1).submit(client.get, "/health")

        assert health.result(timeout=3).status_code == 200
    finally:
        release.set()
        stuck.shutdown(wait=True)
        client.__exit__(None, None, None)


def test_past_the_limit_a_collection_is_refused_at_once_not_after_waiting_for_a_thread():
    """Every Open-Meteo thread busy, the per-minute limit reached: the next POST is a `429` now,
    not after it waited for a thread."""
    release = threading.Event()
    entered = threading.Semaphore(0)

    class Hung(FakeProvider):
        def fetch_current(self, cities):
            entered.release()
            release.wait(30)
            return super().fetch_current(cities)

    stack = Stack(Settings(collection_runs_per_minute=OPEN_METEO_THREADS))
    stack.provider = Hung([reading(TOKYO, 15, 60, 3)])
    stack.app.router.lifespan_context = no_lifespan
    client = TestClient(stack.app).__enter__()
    stuck = ThreadPoolExecutor(OPEN_METEO_THREADS)
    try:
        for _ in range(OPEN_METEO_THREADS):
            stuck.submit(client.post, "/v1/collection-runs", json={"cities": ["Tokyo"]})
        for _ in range(OPEN_METEO_THREADS):
            assert entered.acquire(timeout=5)

        refused = ThreadPoolExecutor(1).submit(
            client.post, "/v1/collection-runs", json={"cities": ["Tokyo"]}
        )

        assert refused.result(timeout=3).status_code == 429
    finally:
        release.set()
        stuck.shutdown(wait=True)
        client.__exit__(None, None, None)


def test_a_collection_stops_calling_open_meteo_once_its_time_is_spent():
    class Slow(FakeGeocoder):
        def search(self, *args, **kwargs):
            time.sleep(0.05)
            return super().search(*args, **kwargs)

    stack = Stack(Settings(collection_time_limit_seconds=0.01))
    stack.geocoder = Slow(LISBON)

    run = stack.client.post("/v1/collection-runs", json={"cities": ["Lisbon", "Quito"]}).json()

    assert stack.geocoder.searches == 1
    assert {f["reason"] for f in run["failures"]} == {"Not collected: the run's 0.01 s were spent"}


def test_a_collection_waits_for_a_thread_only_so_long_then_is_told_to_retry(monkeypatch):
    """Every Open-Meteo thread busy: a collection that cannot start within the queue time is
    refused (`503`, `Retry-After`), and its rate-limit slot is given back."""
    monkeypatch.setattr(collection_runs_routes, "QUEUE_SECONDS", 0.5)
    release = threading.Event()
    entered = threading.Semaphore(0)

    class Hung(FakeProvider):
        def fetch_current(self, cities):
            entered.release()
            release.wait(30)
            return super().fetch_current(cities)

    stack = Stack(Settings(collection_runs_per_minute=OPEN_METEO_THREADS + 1))
    stack.provider = Hung([reading(TOKYO, 15, 60, 3)])
    stack.app.router.lifespan_context = no_lifespan
    client = TestClient(stack.app).__enter__()
    stuck = ThreadPoolExecutor(OPEN_METEO_THREADS)
    try:
        for _ in range(OPEN_METEO_THREADS):
            stuck.submit(client.post, "/v1/collection-runs", json={"cities": ["Tokyo"]})
        for _ in range(OPEN_METEO_THREADS):
            assert entered.acquire(timeout=5)

        refused = client.post("/v1/collection-runs", json={"cities": ["Tokyo"]})

        assert refused.status_code == 503
        assert refused.headers["retry-after"] == "1"
        # The slot came back: the limit (threads + 1) still has room for one more.
        assert stack.app.state.collection_run_limiter.check() is None
    finally:
        release.set()
        stuck.shutdown(wait=True)
        client.__exit__(None, None, None)


def test_a_chart_draws_the_first_50_cities_unless_asked_for_another_number(monkeypatch):
    drawn: list[int] = []

    def counting_chart(rows, *args, **kwargs) -> bytes:
        drawn.append(len(rows))
        return b"\x89PNG"

    monkeypatch.setattr(weather_charts, "render_weather_chart", counting_chart)
    stack = Stack()
    towns = [City(f"geonames:{n}", f"Town {n}", 0, n / 100, "US") for n in range(1, 121)]
    stack.repository.save_run(
        CollectionRun(uuid7(), [], 120, [], OBSERVED_AT, OBSERVED_AT),
        [reading(town, n, 50, 3) for n, town in enumerate(towns)],
    )

    stack.client.get("/v1/weather/charts/temperature.png")
    stack.client.get("/v1/weather/charts/temperature.png", params={"limit": 80})

    assert drawn == [50, 80]


def test_a_chart_waits_for_a_drawing_thread_only_so_long(monkeypatch):
    monkeypatch.setattr(weather_routes, "QUEUE_SECONDS", 0.5)
    release = threading.Event()
    drawing = threading.Semaphore(0)

    def slow_chart(*args, **kwargs) -> bytes:
        drawing.release()
        release.wait(30)
        return b"\x89PNG"

    monkeypatch.setattr(weather_charts, "render_weather_chart", slow_chart)
    stack = Stack()
    stack.repository.save_run(
        CollectionRun(uuid7(), ["Tokyo"], 1, [], OBSERVED_AT, OBSERVED_AT),
        [reading(TOKYO, 15, 60, 3)],
    )
    stack.app.router.lifespan_context = no_lifespan
    client = TestClient(stack.app).__enter__()
    busy = ThreadPoolExecutor(CHART_THREADS)
    try:
        for _ in range(CHART_THREADS):
            busy.submit(client.get, "/v1/weather/charts/temperature.png")
        for _ in range(CHART_THREADS):
            assert drawing.acquire(timeout=5)

        refused = client.get("/v1/weather/charts/temperature.png")

        assert refused.status_code == 503
        assert refused.headers["retry-after"] == "1"
    finally:
        release.set()
        busy.shutdown(wait=True)
        client.__exit__(None, None, None)


def test_an_unconfirmed_save_says_the_run_may_be_stored_and_where_to_look():
    class Unconfirmed(InMemoryRepository):
        def save_run(self, run, readings, supersedes=None):
            raise RunOutcomeUnknownError(run.id)

    stack = Stack()
    stack.repository = Unconfirmed()

    response = stack.client.post("/v1/collection-runs", json={"cities": ["Tokyo"]})

    assert response.status_code == 503
    location = response.headers["location"]
    assert location.startswith("/v1/collection-runs/")
    assert f"GET {location} before collecting again" in response.json()["detail"]
    assert "retry-after" not in response.headers  # not a plain "try again"


def test_a_collection_that_gets_its_thread_after_shutdown_began_never_starts():
    """It passed the route's check while the server was open, then waited for a thread; by the
    time it got one, shutdown had begun. It is refused (`503`, `Retry-After`) without calling
    Open-Meteo, and its rate-limit slot is given back."""
    release = threading.Event()
    entered = threading.Semaphore(0)
    calls = 0

    class Hung(FakeProvider):
        def fetch_current(self, cities):
            nonlocal calls
            calls += 1
            entered.release()
            release.wait(30)
            return super().fetch_current(cities)

    stack = Stack(Settings(collection_runs_per_minute=OPEN_METEO_THREADS + 1))
    stack.provider = Hung([reading(TOKYO, 15, 60, 3)])
    stack.app.router.lifespan_context = no_lifespan
    client = TestClient(stack.app).__enter__()
    stuck = ThreadPoolExecutor(OPEN_METEO_THREADS + 1)
    try:
        for _ in range(OPEN_METEO_THREADS):
            stuck.submit(client.post, "/v1/collection-runs", json={"cities": ["Tokyo"]})
        for _ in range(OPEN_METEO_THREADS):
            assert entered.acquire(timeout=5)
        late = stuck.submit(client.post, "/v1/collection-runs", json={"cities": ["Tokyo"]})
        time.sleep(0.5)  # past the route's check, waiting for a thread
        assert not late.done()

        stack.app.state.runs_in_flight.close_and_wait(0)  # what the lifespan does on shutdown
        release.set()
        refused = late.result(timeout=10)

        assert refused.status_code == 503
        assert refused.headers["retry-after"] == "30"
        assert calls == OPEN_METEO_THREADS
        # Its slot came back: the limit (threads + 1) still has room for one more.
        assert stack.app.state.collection_run_limiter.check() is None
    finally:
        release.set()
        stuck.shutdown(wait=True)
        client.__exit__(None, None, None)
