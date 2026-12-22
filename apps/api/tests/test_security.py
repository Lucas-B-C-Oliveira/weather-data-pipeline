import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from tests.conftest import TOKYO, reading
from tests.fakes import FakeGeocoder, FakeProvider, InMemoryRepository
from weather.api.app import create_app
from weather.api.dependencies import get_collector, get_repository
from weather.api.security import MAX_BODY_BYTES, BodySizeLimit
from weather.collect.collector import WeatherCollector


def client() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_repository] = InMemoryRepository
    return TestClient(app)


def test_every_response_tells_browsers_not_to_sniff_frame_or_refer():
    response = client().get("/v1/collection-runs")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_api_responses_allow_no_script_to_run():
    csp = client().get("/v1/collection-runs").headers["content-security-policy"]

    assert "default-src 'none'" in csp
    assert "script-src" not in csp


def test_the_reference_keeps_the_scripts_it_needs():
    response = client().get("/docs")

    assert response.status_code == 200
    assert "content-security-policy" not in response.headers


def test_refuses_a_body_declared_far_larger_than_any_valid_request():
    response = client().post(
        "/v1/collection-runs",
        content=b"x" * (MAX_BODY_BYTES + 1),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"


def test_refuses_a_chunked_body_that_declares_no_length():
    def chunks():  # 20 MB in 64 KiB pieces: a generator body is sent chunked, with no length
        for _ in range(20 * 1024 * 1024 // (64 * 1024)):
            yield b" " * (64 * 1024)

    response = client().post(
        "/v1/collection-runs", content=chunks(), headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["detail"] == "The request body is larger than 64 KiB."


def test_stops_reading_a_body_as_soon_as_it_passes_the_limit():
    pieces = [{"type": "http.request", "body": b" " * 1024, "more_body": True}] * 20_000
    read = 0

    async def receive():
        nonlocal read
        read += 1
        return pieces[read - 1]

    async def route(scope, receive, send):  # reads the whole body, as FastAPI does
        while (await receive()).get("more_body"):
            pass

    with pytest.raises(HTTPException) as refused:
        asyncio.run(BodySizeLimit(route)({"type": "http"}, receive, None))

    assert refused.value.status_code == 413
    assert read == MAX_BODY_BYTES // 1024 + 1  # 65 KiB read of the 20 MB sent


def test_a_chunked_body_within_the_limit_is_read_as_usual():
    def chunks():
        yield b'{"cities": '
        yield b'["Tokyo"]}'

    app = create_app()
    app.dependency_overrides[get_repository] = InMemoryRepository
    app.dependency_overrides[get_collector] = lambda: WeatherCollector(
        FakeProvider([reading(TOKYO, 15, 60, 3)]), FakeGeocoder()
    )
    response = TestClient(app).post(
        "/v1/collection-runs", content=chunks(), headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 201
    assert response.json()["requested_cities"] == ["Tokyo"]


def test_a_wrong_method_says_which_ones_are_allowed():
    response = client().delete("/v1/collection-runs")

    assert response.status_code == 405
    assert response.headers["allow"] == "GET, HEAD, POST"


def test_head_works_wherever_get_does():
    response = client().head("/v1/collection-runs")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"


def test_a_body_that_is_not_json_is_an_unsupported_media_type():
    response = client().post(
        "/v1/collection-runs", content=b"Tokyo", headers={"Content-Type": "text/plain"}
    )

    assert response.status_code == 415
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_malformed_json_is_a_bad_request():
    response = client().post(
        "/v1/collection-runs", content=b"{bad", headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "The body is not valid JSON."
