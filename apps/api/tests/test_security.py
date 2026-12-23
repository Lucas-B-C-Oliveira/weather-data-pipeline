import asyncio
import base64
import hashlib
import re

from fastapi.testclient import TestClient

from tests.conftest import TOKYO, reading
from tests.fakes import FakeGeocoder, FakeProvider, InMemoryRepository
from weather.api.app import SCALAR_JS_URL, create_app
from weather.api.dependencies import get_collector, get_repository
from weather.api.security import MAX_BODY_BYTES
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


def test_the_reference_allows_only_the_scripts_it_loads():
    response = client().get("/docs")
    csp = response.headers["content-security-policy"]

    assert response.status_code == 200
    assert f"script-src {SCALAR_JS_URL} 'sha256-" in csp
    assert "default-src 'none'" in csp
    assert "connect-src 'self'" in csp
    assert "unsafe-eval" not in csp
    # The page's inline start-up script is allowed by its hash, and only it.
    (inline,) = re.findall(r"<script>(.*?)</script>", response.text, flags=re.DOTALL)
    digest = base64.b64encode(hashlib.sha256(inline.encode()).digest()).decode()
    assert f"'sha256-{digest}'" in csp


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
    """20 MB sent chunked, with no length: the API reads 65 KiB of it, then answers 413."""
    pieces = [{"type": "http.request", "body": b" " * 1024, "more_body": True}] * 20_000
    read = 0
    sent: list[dict] = []

    async def receive():
        nonlocal read
        read += 1
        return pieces[read - 1]

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/collection-runs",
        "raw_path": b"/v1/collection-runs",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json"), (b"transfer-encoding", b"chunked")],
        "http_version": "1.1",
        "scheme": "http",
        "server": ("test", 80),
        "client": ("test", 1),
        "root_path": "",
    }
    app = create_app()
    app.dependency_overrides[get_repository] = InMemoryRepository
    asyncio.run(app(scope, receive, send))

    start = next(message for message in sent if message["type"] == "http.response.start")
    headers = dict(start["headers"])
    assert start["status"] == 413
    assert headers[b"content-type"] == b"application/problem+json"
    assert read == MAX_BODY_BYTES // 1024 + 1  # 65 KiB read of the 20 MB sent


def test_a_body_declared_too_large_is_a_problem_even_where_nothing_reads_it():
    response = client().request(
        "GET",
        "/v1/weather",
        content=b"x" * (MAX_BODY_BYTES + 1),
        headers={"Content-Type": "text/plain"},
    )

    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["x-content-type-options"] == "nosniff"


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
