# ruff: noqa: S105, S106  (fake credentials for a fake token endpoint)
import logging
from urllib.parse import parse_qs

import pytest
import requests
import responses

from connector_sdk import (
    ClientCredentialsAuth,
    HttpClient,
    InvalidResponseError,
    OAuth2Client,
    RefreshTokenAuth,
    RetryPolicy,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)

TOKEN_URL = "https://auth.example.com/oauth/token"
URL = "https://api.example.com/data"
SECRET = "s3cr3t-client-secret"
OAUTH = OAuth2Client(TOKEN_URL, "my-client", SECRET)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def client(auth: requests.auth.AuthBase) -> HttpClient:
    return HttpClient(timeout_seconds=1, retry=RetryPolicy(0, backoff_seconds=0), auth=auth)


def token(access: str, expires_in: int | None = 3600, **extra: str) -> responses.BaseResponse:
    body: dict[str, object] = {"access_token": access, "token_type": "Bearer", **extra}
    if expires_in is not None:
        body["expires_in"] = expires_in
    return responses.post(TOKEN_URL, json=body)


def calls_to(url: str) -> list[requests.PreparedRequest]:
    return [call.request for call in responses.calls if call.request.url.startswith(url)]


def form(request: requests.PreparedRequest) -> dict[str, list[str]]:
    return parse_qs(request.body)


@responses.activate
def test_client_credentials_fetches_a_token_once_and_sends_it_as_bearer():
    token("tok-1")
    responses.get(URL, json={"ok": True})
    http = client(ClientCredentialsAuth(OAUTH, scope="read write"))

    assert http.get_json(URL) == {"ok": True}
    http.get_json(URL)

    [token_request] = calls_to(TOKEN_URL)
    assert form(token_request) == {"grant_type": ["client_credentials"], "scope": ["read write"]}
    assert token_request.headers["Authorization"].startswith("Basic ")
    assert [r.headers["Authorization"] for r in calls_to(URL)] == ["Bearer tok-1"] * 2


@responses.activate
def test_credentials_can_go_in_the_form_body():
    token("tok-1")
    responses.get(URL, json={})
    oauth = OAuth2Client(TOKEN_URL, "my-client", SECRET, credentials_in_body=True)

    client(ClientCredentialsAuth(oauth)).get_json(URL)

    [token_request] = calls_to(TOKEN_URL)
    assert "Authorization" not in token_request.headers
    assert form(token_request) == {
        "grant_type": ["client_credentials"],
        "client_id": ["my-client"],
        "client_secret": [SECRET],
    }


@responses.activate
def test_renews_the_token_shortly_before_it_expires():
    token("tok-1", expires_in=3600)
    token("tok-2", expires_in=3600)
    responses.get(URL, json={})
    clock = Clock()
    http = client(ClientCredentialsAuth(OAUTH, expiry_skew_seconds=60, clock=clock))

    http.get_json(URL)
    clock.now += 3539
    http.get_json(URL)
    clock.now += 2
    http.get_json(URL)

    assert len(calls_to(TOKEN_URL)) == 2
    assert [r.headers["Authorization"] for r in calls_to(URL)] == [
        "Bearer tok-1",
        "Bearer tok-1",
        "Bearer tok-2",
    ]


@responses.activate
def test_a_token_without_a_lifetime_lasts_until_a_401():
    token("tok-1", expires_in=None)
    responses.get(URL, json={})
    clock = Clock()
    http = client(ClientCredentialsAuth(OAUTH, clock=clock))

    http.get_json(URL)
    clock.now += 10**9
    http.get_json(URL)

    assert len(calls_to(TOKEN_URL)) == 1


@responses.activate
def test_a_401_renews_the_token_and_retries_once():
    token("tok-1")
    token("tok-2")
    responses.get(URL, status=401)
    responses.get(URL, json={"ok": True})

    assert client(ClientCredentialsAuth(OAUTH)).get_json(URL) == {"ok": True}

    assert len(calls_to(TOKEN_URL)) == 2
    assert [r.headers["Authorization"] for r in calls_to(URL)] == ["Bearer tok-1", "Bearer tok-2"]


@responses.activate
def test_a_second_401_is_the_answer_not_a_loop():
    token("tok-1")
    token("tok-2")
    responses.get(URL, status=401, body="revoked")

    with pytest.raises(UpstreamRejectedError, match="answered 401"):
        client(ClientCredentialsAuth(OAUTH)).get_json(URL)

    assert len(calls_to(URL)) == 2
    assert len(calls_to(TOKEN_URL)) == 2


@responses.activate
def test_refresh_token_grant_uses_the_rotated_refresh_token_and_reports_it():
    token("tok-1", refresh_token="refresh-2")
    token("tok-2", refresh_token="refresh-2")
    responses.get(URL, json={})
    clock = Clock()
    rotated: list[str] = []
    auth = RefreshTokenAuth(
        OAUTH, refresh_token="refresh-1", on_refresh_token=rotated.append, clock=clock
    )
    http = client(auth)

    http.get_json(URL)
    clock.now += 3600
    http.get_json(URL)

    assert [form(r)["refresh_token"] for r in calls_to(TOKEN_URL)] == [
        ["refresh-1"],
        ["refresh-2"],
    ]
    assert form(calls_to(TOKEN_URL)[0])["grant_type"] == ["refresh_token"]
    assert rotated == ["refresh-2"]


@pytest.mark.parametrize(
    ("answer", "error", "message"),
    [
        ({"status": 503}, UpstreamUnavailableError, "answered 503"),
        (
            {"status": 400, "json": {"error": "invalid_grant", "error_description": "refresh-1"}},
            UpstreamRejectedError,
            "answered 400: invalid_grant",
        ),
        ({"body": "<html>"}, InvalidResponseError, "did not answer with JSON"),
        ({"json": {"token_type": "Bearer"}}, InvalidResponseError, "without an access_token"),
        ({"json": {"access_token": "t", "expires_in": "soon"}}, InvalidResponseError, "expires_in"),
        (
            {"body": requests.ConnectionError(f"refused {SECRET}")},
            UpstreamUnavailableError,
            "Could not reach the token endpoint .*: ConnectionError$",
        ),
    ],
)
@responses.activate
def test_token_endpoint_failures_become_typed_errors_without_secrets(answer, error, message):
    responses.post(TOKEN_URL, **answer)

    with pytest.raises(error, match=message) as raised:
        client(RefreshTokenAuth(OAUTH, refresh_token="refresh-1")).get_json(URL)

    for secret in (SECRET, "refresh-1"):
        assert secret not in str(raised.value)
        assert secret not in repr(raised.value)
    assert not calls_to(URL)


@responses.activate
def test_secrets_never_reach_logs_or_reprs(caplog):
    token("access-tok-1", refresh_token="refresh-2")
    token("access-tok-2")
    responses.get(URL, status=401)
    responses.get(URL, json={})
    auth = RefreshTokenAuth(OAUTH, refresh_token="refresh-1")

    with caplog.at_level(logging.DEBUG):
        client(auth).get_json(URL)

    assert "Fetched an OAuth access token" in caplog.text
    assert "retrying once" in caplog.text
    assert "Refresh token rotated" in caplog.text
    for secret in (SECRET, "refresh-1", "refresh-2", "access-tok-1", "access-tok-2"):
        assert secret not in caplog.text
        assert secret not in repr(auth)
        assert secret not in repr(OAUTH)
