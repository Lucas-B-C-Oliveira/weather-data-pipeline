# ruff: noqa: S105, S106  (fake credentials for a fake token endpoint)
import base64
import contextlib
import gzip
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs

import pytest
import requests
import responses

from connector_sdk import (
    CallBudget,
    ClientCredentialsAuth,
    HttpClient,
    InvalidResponseError,
    OAuth2Client,
    Quota,
    QuotaExhaustedError,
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


def client(auth: requests.auth.AuthBase, **options: Any) -> HttpClient:
    return HttpClient(
        timeout_seconds=1, retry=RetryPolicy(0, backoff_seconds=0), auth=auth, **options
    )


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
        (
            {"json": {"access_token": "t", "token_type": "Bearer", "expires_in": "soon"}},
            InvalidResponseError,
            "expires_in",
        ),
        (
            {"json": {"access_token": "t", "token_type": "Bearer", "expires_in": -5}},
            InvalidResponseError,
            "expires_in",
        ),
        ({"json": {"access_token": "t"}}, InvalidResponseError, "type none, not Bearer"),
        (
            {"json": {"access_token": "t", "token_type": "mac"}},
            InvalidResponseError,
            "type 'mac', not Bearer",
        ),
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

    assert "access token in" in caplog.text
    assert "credential rejected: renewing it and retrying" in caplog.text
    assert "Refresh token rotated" in caplog.text
    for secret in (SECRET, "refresh-1", "refresh-2", "access-tok-1", "access-tok-2"):
        assert secret not in caplog.text
        assert secret not in repr(auth)
        assert secret not in repr(OAUTH)


@responses.activate
def test_a_token_shorter_lived_than_the_skew_is_still_reused_for_half_its_life():
    token("tok-1", expires_in=30)
    token("tok-2", expires_in=30)
    responses.get(URL, json={})
    clock = Clock()
    http = client(ClientCredentialsAuth(OAUTH, expiry_skew_seconds=60, clock=clock))

    http.get_json(URL)
    clock.now += 14
    http.get_json(URL)
    assert len(calls_to(TOKEN_URL)) == 1

    clock.now += 1  # half of its 30 s
    http.get_json(URL)
    assert len(calls_to(TOKEN_URL)) == 2


@responses.activate
def test_the_repeat_after_a_401_is_an_attempt_the_budget_counts_and_the_log_shows(caplog):
    token("tok-1")
    token("tok-2")
    responses.get(URL, status=401)
    responses.get(URL, json={"ok": True})
    budget = CallBudget([Quota(3, 60, "per minute")], clock=lambda: 0.0)
    http = client(ClientCredentialsAuth(OAUTH), call_budget=budget)

    with caplog.at_level(logging.INFO, logger="connector_sdk.http"):
        assert http.get_json(URL) == {"ok": True}

    lines = [r.getMessage() for r in caplog.records]
    assert lines[0].endswith("(attempt 1/2, credential rejected: renewing it and retrying)")
    assert lines[1].endswith("(attempt 2/2)")
    http.get_json(URL)
    with pytest.raises(QuotaExhaustedError):  # 401, its repeat and one more call: 3 spent
        http.get_json(URL)


@responses.activate
def test_the_repeat_after_a_401_is_not_sent_once_the_budget_is_spent():
    token("tok-1")
    responses.get(URL, status=401)
    budget = CallBudget([Quota(1, 60, "per minute")], clock=lambda: 0.0)

    with pytest.raises(QuotaExhaustedError):
        client(ClientCredentialsAuth(OAUTH), call_budget=budget).get_json(URL)

    assert len(calls_to(URL)) == 1


@responses.activate
def test_a_failed_token_request_gets_a_log_line(caplog):
    responses.post(TOKEN_URL, status=503)

    with caplog.at_level(logging.INFO), pytest.raises(UpstreamUnavailableError):
        client(ClientCredentialsAuth(OAUTH)).get_json(URL)

    [line] = [r.getMessage() for r in caplog.records if r.name == "connector_sdk.oauth"]
    assert line.startswith("POST auth.example.com/oauth/token → Token endpoint")
    assert "answered 503" in line
    assert SECRET not in caplog.text


@responses.activate
def test_credentials_are_form_urlencoded_before_going_into_basic_auth():
    token("tok-1")
    responses.get(URL, json={})
    oauth = OAuth2Client(TOKEN_URL, "my client", "p@ss:wörd")

    client(ClientCredentialsAuth(oauth)).get_json(URL)

    [token_request] = calls_to(TOKEN_URL)
    basic = token_request.headers["Authorization"].removeprefix("Basic ")
    assert base64.b64decode(basic).decode() == "my+client:p%40ss%3Aw%C3%B6rd"


@responses.activate
def test_the_token_type_is_case_insensitive():
    responses.post(TOKEN_URL, json={"access_token": "tok-1", "token_type": "bearer"})
    responses.get(URL, json={})

    client(ClientCredentialsAuth(OAUTH)).get_json(URL)

    assert calls_to(URL)[0].headers["Authorization"] == "Bearer tok-1"


def test_closes_the_token_endpoint_connections_when_asked(monkeypatch):
    auth = ClientCredentialsAuth(OAUTH)
    closed: list[bool] = []
    monkeypatch.setattr(auth._session, "close", lambda: closed.append(True))

    auth.close()

    assert closed == [True]


@responses.activate
def test_the_token_request_has_a_connect_and_a_read_timeout():
    token("tok-1")
    responses.get(URL, json={})
    oauth = OAuth2Client(
        TOKEN_URL, "my-client", SECRET, timeout_seconds=7, connect_timeout_seconds=2
    )

    client(ClientCredentialsAuth(oauth)).get_json(URL)

    assert calls_to(TOKEN_URL)[0].req_kwargs["timeout"] == (2, 7)


class SlowTokenHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        time.sleep(4)  # an authorization server that stalls
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def slow_token_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowTokenHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/token"
    server.shutdown()
    server.server_close()


def test_a_stalling_token_endpoint_is_cut_at_the_calls_deadline(slow_token_url):
    auth = ClientCredentialsAuth(OAuth2Client(slow_token_url, "my-client", SECRET))
    http = HttpClient(timeout_seconds=10, deadline_seconds=1, retry=RetryPolicy(0), auth=auth)
    started = time.monotonic()

    with pytest.raises(UpstreamUnavailableError):
        http.get_json(URL)

    assert time.monotonic() - started < 2  # not the token endpoint's 4 s


def test_waiting_for_another_threads_token_ends_at_the_calls_deadline():
    auth = ClientCredentialsAuth(OAUTH)
    auth._lock.acquire()  # another thread is renewing, and taking its time
    http = HttpClient(timeout_seconds=10, deadline_seconds=0.5, retry=RetryPolicy(0), auth=auth)
    started = time.monotonic()
    try:
        with pytest.raises(UpstreamUnavailableError):
            http.get_json(URL)
    finally:
        auth._lock.release()

    assert time.monotonic() - started < 1.5


# Nested past Python's recursion limit (60,000 levels raise RecursionError on CPython 3.14), and
# under the 64 KiB a token answer may hold, so the parser is what refuses it.
DEEP = "[" * 60_000


@pytest.mark.parametrize(
    ("status", "error", "message"),
    [
        (200, InvalidResponseError, "did not answer with JSON"),
        (400, UpstreamRejectedError, "answered 400: no error code"),
    ],
)
@responses.activate
def test_a_token_answer_nested_too_deeply_is_a_typed_error_not_a_crash(status, error, message):
    responses.post(TOKEN_URL, status=status, body=DEEP, content_type="application/json")

    with pytest.raises(error, match=message):
        client(ClientCredentialsAuth(OAUTH)).get_json(URL)


class GzipBombTokenHandler(BaseHTTPRequestHandler):
    body = gzip.compress(b'{"access_token": "' + b"a" * (5 * 1024 * 1024) + b'"}', 9)

    def do_POST(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(self.body)

    def log_message(self, *_: object) -> None:
        pass


def test_a_token_answer_larger_than_allowed_once_decoded_is_refused():
    server = ThreadingHTTPServer(("127.0.0.1", 0), GzipBombTokenHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token_url = f"http://127.0.0.1:{server.server_address[1]}/token"
    try:
        with pytest.raises(InvalidResponseError, match="answered more than 65,536 bytes"):
            client(ClientCredentialsAuth(OAuth2Client(token_url, "id", SECRET))).get_json(URL)
    finally:
        server.shutdown()
        server.server_close()


@responses.activate
def test_a_token_endpoint_that_redirects_is_not_followed():
    responses.post(TOKEN_URL, status=307, headers={"Location": "https://evil.example.com/token"})
    responses.post("https://evil.example.com/token", json={"access_token": "t"})

    with pytest.raises(UpstreamRejectedError, match="a redirect, not followed"):
        client(ClientCredentialsAuth(OAUTH)).get_json(URL)

    assert not calls_to("https://evil.example.com")
