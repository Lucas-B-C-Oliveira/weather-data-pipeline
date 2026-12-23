"""How the API answers when what it depends on fails: the database, Open-Meteo, or its own code."""

import logging

import pytest
from connector_sdk import (
    InvalidRequestError,
    QuotaExhaustedError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from fastapi import APIRouter
from fastapi.testclient import TestClient

from tests.conftest import LISBON, TOKYO, reading
from tests.fakes import FakeGeocoder, FakeProvider, InMemoryRepository
from weather.api.app import create_app
from weather.api.dependencies import get_collector, get_geocoder, get_repository
from weather.api.problems import DATABASE_UNAVAILABLE, UPSTREAM_UNAVAILABLE
from weather.collect.collector import WeatherCollector
from weather.config import Settings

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
