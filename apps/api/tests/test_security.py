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


def test_refuses_a_body_far_larger_than_any_valid_request():
    response = client().post(
        "/v1/collection-runs",
        content=b"x" * (MAX_BODY_BYTES + 1),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"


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
