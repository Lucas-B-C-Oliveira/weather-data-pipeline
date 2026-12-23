import pytest
from fastapi.testclient import TestClient

from tests.conftest import LISBON, TOKYO, reading
from tests.fakes import FakeGeocoder, FakeProvider, InMemoryRepository
from weather.api.app import create_app
from weather.api.dependencies import get_collector, get_geocoder, get_repository
from weather.api.rate_limit import SlidingWindowLimiter
from weather.collect.collector import WeatherCollector
from weather.config import Settings
from weather.errors import RateLimitedError


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class TestSlidingWindowLimiter:
    def test_allows_up_to_the_limit_then_says_how_long_to_wait(self):
        clock = FakeClock()
        limiter = SlidingWindowLimiter(2, window_seconds=60, clock=clock)

        limiter.acquire()
        clock.now += 10
        limiter.acquire()
        clock.now += 5
        with pytest.raises(RateLimitedError) as raised:
            limiter.acquire()

        # The first call leaves the window 60 s after it was made: 45 s from now.
        assert raised.value.retry_after_seconds == 45

    def test_frees_a_slot_once_the_oldest_call_leaves_the_window(self):
        clock = FakeClock()
        limiter = SlidingWindowLimiter(1, window_seconds=60, clock=clock)

        limiter.acquire()
        clock.now += 60
        limiter.acquire()

    def test_a_refused_call_does_not_count(self):
        clock = FakeClock()
        limiter = SlidingWindowLimiter(1, window_seconds=60, clock=clock)

        limiter.acquire()
        for _ in range(5):
            with pytest.raises(RateLimitedError):
                limiter.acquire()
        clock.now += 60
        limiter.acquire()

    def test_rejects_a_limit_that_allows_nothing(self):
        with pytest.raises(ValueError, match="must be positive"):
            SlidingWindowLimiter(0, window_seconds=60)


def test_collections_past_the_limit_get_429_with_retry_after():
    geocoder = FakeGeocoder()
    app = create_app(Settings(collection_runs_per_minute=1))
    app.dependency_overrides[get_repository] = InMemoryRepository
    app.dependency_overrides[get_collector] = lambda: WeatherCollector(
        FakeProvider([reading(TOKYO, 15, 60, 3)]), geocoder
    )
    client = TestClient(app)

    assert client.post("/v1/collection-runs", json={"cities": ["Tokyo"]}).status_code == 201
    response = client.post("/v1/collection-runs", json={"cities": ["Tokyo"]})

    assert response.status_code == 429
    assert response.headers["content-type"] == "application/problem+json"
    assert 1 <= int(response.headers["retry-after"]) <= 60
    assert "Try again in" in response.json()["detail"]
    # Reads of our own data are never limited.
    assert client.get("/v1/collection-runs").status_code == 200


def test_place_searches_past_the_limit_get_429_with_retry_after():
    # Each search is an Open-Meteo call: unlimited, it could spend the whole day's quota.
    app = create_app(Settings(location_searches_per_minute=2))
    app.dependency_overrides[get_geocoder] = lambda: FakeGeocoder(LISBON)
    client = TestClient(app)

    for _ in range(2):
        assert client.get("/v1/locations", params={"name": "Lisbon"}).status_code == 200
    response = client.get("/v1/locations", params={"name": "Lisbon"})

    assert response.status_code == 429
    assert "place searches per minute" in response.json()["detail"]
    assert int(response.headers["retry-after"]) >= 1
