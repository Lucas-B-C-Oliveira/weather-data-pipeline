from fastapi.testclient import TestClient

from tests.fakes import InMemoryRepository
from weather.api.app import create_app
from weather.api.dependencies import get_repository
from weather.api.security import MAX_BODY_BYTES


def client() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_repository] = InMemoryRepository
    return TestClient(app)


def test_every_response_tells_browsers_not_to_sniff_frame_or_refer():
    response = client().get("/v1/runs")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_api_responses_allow_no_script_to_run():
    csp = client().get("/v1/runs").headers["content-security-policy"]

    assert "default-src 'none'" in csp
    assert "script-src" not in csp


def test_the_reference_keeps_the_scripts_it_needs():
    response = client().get("/docs")

    assert response.status_code == 200
    assert "content-security-policy" not in response.headers


def test_refuses_a_body_far_larger_than_any_valid_request():
    response = client().post(
        "/v1/runs",
        content=b"x" * (MAX_BODY_BYTES + 1),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"
