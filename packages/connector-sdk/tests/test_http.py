import contextlib
import gzip
import io
import json
import logging
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest
import requests
import responses
import urllib3
from requests.auth import HTTPBasicAuth

from connector_sdk import (
    CallBudget,
    FailedResponse,
    HttpClient,
    InvalidRequestError,
    InvalidResponseError,
    Quota,
    QuotaExhaustedError,
    RetryPolicy,
    UpstreamRejectedError,
    UpstreamUnavailableError,
    printable,
    transport,
)

URL = "https://api.example.com/data"
# Also matches the URL with credentials in it.
ANY_DATA_URL = re.compile(r"https://(.*@)?api\.example\.com/data.*")


def client(max_retries: int = 0, backoff_seconds: float = 0, **options) -> HttpClient:
    return HttpClient(timeout_seconds=1, retry=RetryPolicy(max_retries, backoff_seconds), **options)


@responses.activate
def test_returns_the_json_body():
    responses.get(URL, json={"ok": True})

    assert client().get_json(URL, {"q": "x"}) == {"ok": True}
    assert responses.calls[0].request.params == {"q": "x"}


@responses.activate
def test_retries_transient_failures_with_backoff_or_the_wait_asked_for():
    responses.get(URL, status=503)
    responses.get(URL, status=429, headers={"Retry-After": "7"})
    responses.get(URL, body=requests.ConnectTimeout("slow"))
    responses.get(URL, json={"ok": True})
    waits: list[float] = []

    assert client(3, backoff_seconds=0.5, sleep=waits.append).get_json(URL) == {"ok": True}
    # Backoff 0.5 s, then Retry-After's 7 s (longer than the 1 s backoff), then 2 s.
    assert waits == [0.5, 7, 2]
    assert len(responses.calls) == 4


@responses.activate
def test_logs_every_attempt_with_its_outcome_and_the_wait_before_the_next(caplog):
    responses.get(URL, status=503)
    responses.get(URL, body=requests.ConnectionError("refused"))
    responses.get(URL, json={})

    with caplog.at_level(logging.INFO, logger="connector_sdk.http"):
        client(2, backoff_seconds=1, sleep=lambda _: None).get_json(URL, {"api_key": "s3cr3t"})

    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 3
    assert lines[0].startswith("GET https://api.example.com/data?api_key=*** → 503 in ")
    assert lines[0].endswith("(attempt 1/3, retrying in 1 s)")
    assert " → connection failed in " in lines[1]
    assert lines[1].endswith("(attempt 2/3, retrying in 2 s)")
    assert lines[2].endswith("(attempt 3/3)")
    assert "s3cr3t" not in caplog.text


@responses.activate
def test_does_not_wait_longer_than_the_policy_allows():
    responses.get(URL, status=503, headers={"Retry-After": "3600"})

    with pytest.raises(UpstreamUnavailableError, match="answered 503"):
        client(3, sleep=pytest.fail).get_json(URL)
    assert len(responses.calls) == 1


@responses.activate
def test_gives_up_after_the_last_retry_as_unavailable():
    responses.get(URL, status=503)

    with pytest.raises(UpstreamUnavailableError, match="answered 503"):
        client(max_retries=1).get_json(URL)


@pytest.mark.parametrize("status", [501, 505, 511])
@responses.activate
def test_a_lasting_server_failure_is_unavailable_without_retrying(status):
    responses.get(URL, status=status, body="not implemented")

    with pytest.raises(UpstreamUnavailableError, match=f"answered {status}"):
        client(max_retries=3, sleep=pytest.fail).get_json(URL)
    assert len(responses.calls) == 1


@pytest.mark.parametrize("status", [400, 401, 404, 422])
@responses.activate
def test_never_retries_a_rejection(status):
    responses.get(URL, status=status, body="latitude is required")

    with pytest.raises(UpstreamRejectedError, match=f"answered {status} ") as raised:
        client(max_retries=3).get_json(URL)
    assert len(responses.calls) == 1
    assert raised.value.status == status
    assert raised.value.body_excerpt == "latitude is required"


@pytest.mark.parametrize(
    ("status", "error"), [(400, UpstreamRejectedError), (503, UpstreamUnavailableError)]
)
@responses.activate
def test_an_error_says_where_and_what_never_the_query_credentials_or_the_body(status, error):
    responses.get(ANY_DATA_URL, status=status, body="bad token=s3cr3t " + "x" * 500)

    with pytest.raises(error) as raised:
        client().get_json("https://user:pa55@api.example.com/data", {"token": "s3cr3t"})

    assert str(raised.value) == (
        f"api.example.com/data answered {status} ({HTTPStatus(status).phrase})"
    )
    # What the API said is kept for logs, cut short, and never part of the message.
    assert raised.value.status == status
    assert raised.value.body_excerpt is not None
    assert raised.value.body_excerpt.startswith("bad token=s3cr3t")
    assert len(raised.value.body_excerpt) == 200
    assert raised.value.__cause__ is None


@responses.activate
def test_a_body_that_is_not_json_is_reported_without_the_query():
    responses.get(URL, body="<html>")

    with pytest.raises(InvalidResponseError) as raised:
        client().get_json(URL, {"api_key": "s3cr3t"})

    assert str(raised.value) == "api.example.com/data did not answer with JSON"
    assert raised.value.body_excerpt == "<html>"


@pytest.mark.parametrize(
    "url", ["not a url", "api.example.com/data", "ftp://api.example.com/data", "https://"]
)
@responses.activate
def test_a_url_no_request_can_go_to_is_a_typed_error_and_nothing_is_sent(url):
    budget = CallBudget([Quota(1, 60, "per minute")], clock=lambda: 0.0)

    with pytest.raises(InvalidRequestError, match="Not a URL a request can go to"):
        client(max_retries=3, sleep=pytest.fail, call_budget=budget).get_json(url)

    assert not responses.calls
    budget.spend()  # nothing was counted


@responses.activate
def test_a_url_requests_cannot_send_fails_at_once_without_retrying(monkeypatch):
    http = client(max_retries=3, sleep=pytest.fail)

    def refuse(*_: object, **__: object) -> None:
        raise requests.exceptions.InvalidURL("bad label in https://api.example.com/?token=s3cr3t")

    monkeypatch.setattr(requests.Session, "get", refuse)
    with pytest.raises(InvalidRequestError) as raised:
        http.get_json(URL)

    assert str(raised.value) == "Could not send a request to api.example.com/data: InvalidURL"


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (requests.ConnectionError("refused"), "connection failed"),
        (requests.exceptions.ProxyError("refused"), "the proxy refused the connection"),
        (requests.ConnectTimeout("slow"), "timed out connecting"),
        (requests.ReadTimeout("slow"), "timed out waiting for the answer"),
        (requests.exceptions.SSLError("bad certificate"), "the TLS handshake failed"),
    ],
)
@responses.activate
def test_reports_an_unreachable_host_in_a_few_words(failure, reason, caplog):
    # requests' own text repeats the whole URL, query included: none of it reaches the reason.
    failure.args = (
        f"HTTPSConnectionPool(host='api.example.com'): Max retries: {URL}?token=secret",
    )
    responses.get(URL, body=failure)

    with caplog.at_level(logging.INFO), pytest.raises(UpstreamUnavailableError) as raised:
        client().get_json(URL, {"token": "secret"})

    assert str(raised.value) == f"Could not reach api.example.com: {reason}"
    assert raised.value.__cause__ is None
    assert "secret" not in caplog.text


@responses.activate
def test_says_how_many_retries_failed():
    responses.get(URL, body=requests.ConnectionError("refused"))

    with pytest.raises(UpstreamUnavailableError, match=r"connection failed \(after 1 retry\)$"):
        client(max_retries=1, sleep=lambda _: None).get_json(URL)


@responses.activate
def test_says_how_many_retries_failed_when_several():
    responses.get(URL, body=requests.ConnectionError("refused"))

    with pytest.raises(UpstreamUnavailableError) as raised:
        client(max_retries=2, sleep=lambda _: None).get_json(URL)

    assert str(raised.value).endswith("connection failed (after 2 retries)")
    assert len(responses.calls) == 3


@responses.activate
def test_identifies_itself_and_authenticates_when_asked():
    responses.get(URL, json={})

    client(user_agent="my-connector/2.0", auth=HTTPBasicAuth("key", "")).get_json(URL)

    headers = responses.calls[0].request.headers
    assert headers["User-Agent"] == "my-connector/2.0"
    assert headers["Authorization"].startswith("Basic ")


@responses.activate
def test_stops_before_sending_once_the_call_budget_is_spent():
    responses.get(URL, json={})
    budget = CallBudget([Quota(2, 3600, "per hour")], clock=lambda: 0.0)
    http = client(call_budget=budget)

    http.get_json(URL)
    http.get_json(URL)
    with pytest.raises(QuotaExhaustedError, match="Quota of 2 calls per hour spent"):
        http.get_json(URL)
    assert len(responses.calls) == 2


@responses.activate
def test_a_heavy_call_spends_its_weight_on_every_attempt():
    responses.get(URL, status=503)
    responses.get(URL, json={})
    budget = CallBudget([Quota(4, 60, "per minute")], clock=lambda: 0.0)
    http = client(max_retries=1, call_budget=budget)

    http.get_json(URL, weight=2)  # two attempts: 2 + 2

    with pytest.raises(QuotaExhaustedError, match="Quota of 4 calls per minute spent"):
        http.get_json(URL, weight=0.5)
    assert len(responses.calls) == 2


@pytest.mark.parametrize("weight", [0, -1, float("nan"), float("inf")])
def test_a_weight_must_be_a_positive_number(weight):
    with pytest.raises(ValueError, match="weight must be a positive number"):
        client().get_json(URL, weight=weight)


@responses.activate
def test_logs_never_show_credentials_in_the_url(caplog):
    responses.get(ANY_DATA_URL, json={})

    with caplog.at_level(logging.INFO, logger="connector_sdk.http"):
        client().get_json("https://user:pa55@api.example.com/data#frag", {"q": "x"})

    assert caplog.records[0].getMessage().startswith("GET https://api.example.com/data?q=x → 200")
    assert "pa55" not in caplog.text


@responses.activate
def test_hands_back_headers_and_final_url_when_asked():
    responses.get(
        URL, json=[1], headers={"Link": '<https://api.example.com/data?page=2>; rel="next"'}
    )

    response = client().get_json_response(URL, {"page": 1})

    assert response.body == [1]
    assert response.headers["link"].endswith('rel="next"')
    assert response.url == f"{URL}?page=1"


def test_keeps_idle_sessions_up_to_the_pool_size_or_the_in_flight_cap():
    assert client(pool_maxsize=40)._sessions._keep == 40
    assert client(pool_maxsize=40, max_concurrent_requests=2)._sessions._keep == 2


@pytest.mark.parametrize("option", [{"pool_maxsize": 0}, {"max_concurrent_requests": 0}])
def test_refuses_a_pool_or_a_concurrency_below_one(option):
    with pytest.raises(ValueError, match="at least 1"):
        client(**option)


def serve(handler: type[BaseHTTPRequestHandler]) -> Iterator[str]:
    """A local HTTP server for one test; yields its URL."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/data"
    server.shutdown()
    server.server_close()


def raw_server(answer: Callable[[socket.socket], None]) -> Iterator[str]:
    """A server that answers each connection with `answer`, byte by byte if it likes."""
    listener = socket.create_server(("127.0.0.1", 0))

    def handle(conn: socket.socket) -> None:
        with conn:
            conn.recv(65536)
            with contextlib.suppress(OSError):
                answer(conn)

    def accept() -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=handle, args=(conn,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    yield f"http://127.0.0.1:{listener.getsockname()[1]}/data"
    listener.close()


def fake_response(status: int = 200, body: bytes = b"{}") -> requests.Response:
    """A response as requests builds it from a stream: the body read from `raw`."""
    response = requests.Response()
    response.status_code = status
    response.raw = urllib3.HTTPResponse(body=io.BytesIO(body), preload_content=False)
    return response


def test_never_has_more_requests_in_flight_than_allowed(monkeypatch):
    http = client(max_concurrent_requests=2)
    in_flight = 0
    most = 0
    lock = threading.Lock()

    def slow_get(*_: object, **__: object) -> requests.Response:
        nonlocal in_flight, most
        with lock:
            in_flight += 1
            most = max(most, in_flight)
        time.sleep(0.02)
        with lock:
            in_flight -= 1
        return fake_response()

    # Every thread has its own Session: patch the class, not one instance.
    monkeypatch.setattr(requests.Session, "get", slow_get)
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(lambda _: http.get_json(URL), range(16))) == [{}] * 16

    assert most == 2


def test_closes_every_session_when_asked_or_when_the_with_block_ends(monkeypatch):
    closed: list[requests.Session] = []
    # A lambda, so that it binds as a method and receives the Session.
    monkeypatch.setattr(requests.Session, "close", lambda session: closed.append(session))  # noqa: PLW0108
    http = client()
    with http._sessions.lend() as first, http._sessions.lend() as second:
        pass  # both back in the pool, idle

    http.close()

    assert {id(first), id(second)} == set(map(id, closed))
    closed.clear()
    with http as same:
        assert same is http
        with http._sessions.lend() as reopened:  # used again after close: a new Session
            assert reopened not in (first, second)
    assert closed == [reopened]


def test_no_two_requests_share_a_session_at_once(monkeypatch):
    in_use: set[int] = set()
    shared = []
    lock = threading.Lock()

    def get(session: requests.Session, *_: object, **__: object) -> requests.Response:
        with lock:
            if id(session) in in_use:
                shared.append(id(session))
            in_use.add(id(session))
        time.sleep(0.01)
        with lock:
            in_use.discard(id(session))
        return fake_response()

    monkeypatch.setattr(requests.Session, "get", get)
    http = client()
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: http.get_json(URL), range(32)))

    assert not shared


class OkHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive: a kept Session keeps its socket open

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def ok_server():
    yield from serve(OkHandler)


def test_threads_that_come_and_go_leave_no_session_behind(ok_server):
    http = client(pool_maxsize=3)

    for _ in range(50):  # a server's worker threads, each retired after one call
        thread = threading.Thread(target=http.get_json, args=(ok_server,))
        thread.start()
        thread.join()

    assert http._sessions.sessions() <= 3
    http.close()
    assert http._sessions.sessions() == 0


@responses.activate
def test_adds_the_jitter_asked_for_to_every_wait():
    responses.get(URL, status=503)
    responses.get(URL, json={})
    waits: list[float] = []
    http = HttpClient(
        timeout_seconds=1,
        retry=RetryPolicy(1, backoff_seconds=0.5, jitter_seconds=0.25),
        sleep=waits.append,
        jitter=lambda low, high: high,
    )

    http.get_json(URL)

    assert waits == [0.75]


@responses.activate
def test_a_429_that_says_when_to_come_back_is_a_spent_quota_once_retries_end():
    responses.get(URL, status=429, headers={"Retry-After": "3600"}, body="hourly limit")

    with pytest.raises(QuotaExhaustedError) as raised:
        client(3, sleep=pytest.fail).get_json(URL)

    assert raised.value.retry_after_seconds == 3600
    assert raised.value.status == 429
    assert str(raised.value) == "api.example.com/data answered 429 (Too Many Requests)"
    assert len(responses.calls) == 1


@responses.activate
def test_a_429_without_retry_after_is_retried_by_default_and_then_unavailable():
    responses.get(URL, status=429)

    with pytest.raises(UpstreamUnavailableError) as raised:
        client(2, sleep=lambda _: None).get_json(URL)

    assert not isinstance(raised.value, QuotaExhaustedError)
    assert len(responses.calls) == 3


@responses.activate
def test_a_429_without_retry_after_can_be_a_spent_quota_at_once():
    responses.get(URL, status=429)
    http = HttpClient(
        timeout_seconds=1,
        retry=RetryPolicy(3, retry_429_without_retry_after=False),
        sleep=pytest.fail,
    )

    with pytest.raises(QuotaExhaustedError) as raised:
        http.get_json(URL)

    assert raised.value.retry_after_seconds is None
    assert len(responses.calls) == 1


def reason_from_json(response: FailedResponse) -> str | None:
    return response.json().get("reason")


@responses.activate
def test_repeats_the_reason_a_connector_reads_when_it_is_safe():
    responses.get(URL, status=400, json={"reason": "Parameter count must be between 1 and 100."})

    with pytest.raises(UpstreamRejectedError) as raised:
        client(error_reason=reason_from_json).get_json(URL, {"count": 0})

    assert str(raised.value) == (
        "api.example.com/data answered 400 (Bad Request): "
        "Parameter count must be between 1 and 100."
    )


@pytest.mark.parametrize(
    "reason",
    [
        pytest.param("Cannot initialize WeatherVariable from tempeture_2m", id="echoes the query"),
        pytest.param("Invalid key S3CR3T-KEY", id="echoes a secret, even one logs mask"),
        pytest.param("x" * 121, id="too long"),
        pytest.param("two\nlines", id="not one line"),
        pytest.param("", id="empty"),
    ],
)
@responses.activate
def test_leaves_out_a_reason_that_is_not_safe_to_repeat(reason):
    responses.get(URL, status=400, json={"reason": reason})

    with pytest.raises(UpstreamRejectedError) as raised:
        client(error_reason=reason_from_json).get_json(
            URL, {"hourly": "tempeture_2m", "api_key": "s3cr3t-key"}
        )

    assert str(raised.value) == "api.example.com/data answered 400 (Bad Request)"


@responses.activate
def test_a_reason_reader_that_breaks_does_not_hide_the_failure():
    responses.get(URL, status=400, body="<html>")

    with pytest.raises(UpstreamRejectedError, match=r"answered 400 \(Bad Request\)$"):
        client(error_reason=reason_from_json).get_json(URL)


@responses.activate
def test_sends_a_connect_and_a_read_timeout():
    responses.get(URL, json={})
    http = HttpClient(timeout_seconds=12, connect_timeout_seconds=4)

    http.get_json(URL)

    assert responses.calls[0].request.req_kwargs["timeout"] == (4, 12)


@responses.activate
def test_the_connect_timeout_defaults_to_requests_advice():
    responses.get(URL, json={})

    HttpClient(timeout_seconds=10).get_json(URL)

    assert responses.calls[0].request.req_kwargs["timeout"] == (3.05, 10)


@pytest.mark.parametrize("option", [{"timeout_seconds": 0}, {"connect_timeout_seconds": -1}])
def test_refuses_a_timeout_that_is_not_positive(option):
    with pytest.raises(ValueError, match="timeouts must be positive"):
        HttpClient(**option)


class DrippingHandler(BaseHTTPRequestHandler):
    """Answers 200 and then sends its body a byte every 0.2 s: each byte resets the read timeout."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "100")
        self.end_headers()
        try:
            for _ in range(100):
                self.wfile.write(b" ")
                self.wfile.flush()
                time.sleep(0.2)
        except BrokenPipeError, ConnectionResetError:
            pass

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def dripping_server():
    yield from serve(DrippingHandler)


def test_a_server_that_drips_its_answer_cannot_hold_a_call_past_the_deadline(dripping_server):
    """Guards the deadline check between body reads (`read1`, one socket call each). It passes
    without the watchdog: the header-drip and deflate cases below are the ones that need it."""
    client_ = HttpClient(timeout_seconds=0.5, deadline_seconds=1, retry=RetryPolicy(0))
    started = time.monotonic()

    with pytest.raises(UpstreamUnavailableError) as raised:
        client_.get_json(dripping_server)

    assert re.fullmatch(r"127\.0\.0\.1:\d+ gave no answer within 1 s", str(raised.value))
    assert time.monotonic() - started < 2  # a 0.5 s read timeout alone would wait 20 s


def test_a_call_waits_for_a_free_slot_only_until_the_deadline_and_spends_nothing():
    budget = CallBudget([Quota(1, 60, "per minute")], clock=lambda: 0.0)
    http_ = client(max_concurrent_requests=1, deadline_seconds=0.3, call_budget=budget)
    assert http_._in_flight is not None
    http_._in_flight.acquire()  # another call holds the only slot
    started = time.monotonic()

    with pytest.raises(UpstreamUnavailableError, match=r"gave no answer within 0\.3 s"):
        http_.get_json(URL)

    assert time.monotonic() - started < 1
    budget.spend()  # the call that got no slot counted nothing


@responses.activate
def test_does_not_start_a_retry_the_deadline_would_cut_short():
    responses.get(URL, status=503)

    with pytest.raises(UpstreamUnavailableError, match=r"answered 503 \(Service Unavailable\)$"):
        HttpClient(
            timeout_seconds=1, deadline_seconds=0.5, retry=RetryPolicy(3, backoff_seconds=1),
            sleep=pytest.fail,
        ).get_json(URL)  # fmt: skip

    assert len(responses.calls) == 1


@responses.activate
def test_a_read_timeout_is_not_retried_when_the_policy_says_so():
    responses.get(URL, body=requests.ReadTimeout("slow"))
    http_ = HttpClient(
        timeout_seconds=1, retry=RetryPolicy(3, retry_read_timeouts=False), sleep=pytest.fail
    )

    with pytest.raises(UpstreamUnavailableError, match=r"timed out waiting for the answer$"):
        http_.get_json(URL)

    assert len(responses.calls) == 1


@responses.activate
def test_a_connect_timeout_is_still_retried_when_read_timeouts_are_not():
    responses.get(URL, body=requests.ConnectTimeout("slow"))
    responses.get(URL, json={})

    http_ = HttpClient(
        timeout_seconds=1, retry=RetryPolicy(1, retry_read_timeouts=False), sleep=lambda _: None
    )

    assert http_.get_json(URL) == {}


@responses.activate
def test_says_when_the_hosts_name_could_not_be_resolved():
    resolution = urllib3.exceptions.NameResolutionError(
        "api.open-meteo.invalid", None, OSError("nodename nor servname provided")
    )
    failure = requests.ConnectionError(
        urllib3.exceptions.MaxRetryError(None, "/v1/forecast", reason=resolution)
    )
    responses.get(URL, body=failure)

    with pytest.raises(UpstreamUnavailableError) as raised:
        client().get_json(URL)

    assert str(raised.value) == (
        "Could not reach api.example.com: its name could not be resolved (offline, or no DNS)"
    )


@responses.activate
def test_sends_headers_with_the_request_never_in_the_url_or_the_log(caplog):
    responses.get(URL, json={})

    with caplog.at_level(logging.DEBUG):
        client().get_json(URL, {"q": "x"}, headers={"x-api-key": "k3y-s3cr3t"})

    request = responses.calls[0].request
    assert request.headers["x-api-key"] == "k3y-s3cr3t"
    assert "k3y-s3cr3t" not in request.url
    assert "k3y-s3cr3t" not in caplog.text


@responses.activate
def test_leaves_out_a_reason_that_repeats_a_header_sent():
    responses.get(URL, status=403, json={"reason": "Key k3y-s3cr3t is not valid"})

    with pytest.raises(UpstreamRejectedError) as raised:
        client(error_reason=reason_from_json).get_json(URL, headers={"x-api-key": "k3y-s3cr3t"})

    assert str(raised.value) == "api.example.com/data answered 403 (Forbidden)"


@responses.activate
def test_a_connector_can_say_which_answers_mean_a_spent_quota():
    responses.get(URL, status=403, json={"reason": "Your API key is over quota."})

    def over_quota(failed: FailedResponse) -> bool:
        return failed.status == 403 and failed.json() == {"reason": "Your API key is over quota."}

    with pytest.raises(QuotaExhaustedError) as raised:
        client(3, sleep=pytest.fail, quota_spent=over_quota).get_json(URL)

    assert (raised.value.status, raised.value.retry_after_seconds) == (403, None)
    assert len(responses.calls) == 1


def test_a_failed_response_reads_its_json_or_none():
    assert FailedResponse(400, {}, '{"a": 1}').json() == {"a": 1}
    assert FailedResponse(400, {}, "<html>").json() is None


def drip_headers(conn: socket.socket) -> None:
    conn.sendall(b"HTTP/1.1 200 OK\r\n")
    for i in range(100):
        conn.sendall(f"X-H{i}: a\r\n".encode())  # each line resets the read timeout
        time.sleep(0.2)


def deflate_that_never_decodes(conn: socket.socket) -> None:
    conn.sendall(
        b"HTTP/1.1 200 OK\r\nContent-Encoding: deflate\r\nTransfer-Encoding: chunked\r\n\r\n"
        b"2\r\n\x78\x9c\r\n"  # a zlib header...
    )
    block = b"\x00\x00\x00\xff\xff"  # ...then empty stored blocks: bytes that decode to nothing
    for _ in range(100):
        conn.sendall(b"%x\r\n" % len(block) + block + b"\r\n")
        time.sleep(0.2)


@pytest.mark.parametrize("answer", [drip_headers, deflate_that_never_decodes])
def test_the_deadline_holds_whatever_the_server_drips(answer):
    """Guards the watchdog (`transport.watching`): headers arrive inside http.client and an empty
    deflate stream inside urllib3's decoder, where no check between reads ever runs. Only shutting
    the socket down ends them."""
    url = next(raw_server(answer))
    http_ = HttpClient(timeout_seconds=1, deadline_seconds=1, retry=RetryPolicy(0))
    started = time.monotonic()

    with pytest.raises(UpstreamUnavailableError, match="gave no answer within 1 s"):
        http_.get_json(url)

    assert time.monotonic() - started < 2.5  # without the watchdog: 20 s


def test_a_stuck_call_does_not_starve_the_next_one_past_its_deadline(ok_server):
    stuck = next(raw_server(drip_headers))
    http_ = HttpClient(
        timeout_seconds=1, deadline_seconds=1, max_concurrent_requests=1, retry=RetryPolicy(0)
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(http_.get_json, stuck)
        time.sleep(0.1)
        with pytest.raises(UpstreamUnavailableError):
            first.result(timeout=3)
    assert http_.get_json(ok_server) == {}  # the slot came back


def test_waits_for_the_rate_limiter_only_while_the_deadline_allows_and_spends_nothing(ok_server):
    budget = CallBudget([Quota(2, 60, "per minute")], clock=lambda: 0.0)
    http_ = HttpClient(
        timeout_seconds=1, deadline_seconds=1, max_requests_per_second=0.2, call_budget=budget
    )
    http_.get_json(ok_server)  # the next turn is 5 s away
    started = time.monotonic()

    with pytest.raises(UpstreamUnavailableError, match="gave no answer within 1 s"):
        http_.get_json(ok_server)

    assert time.monotonic() - started < 0.5  # refused at once, not after sleeping 5 s
    budget.spend()  # the refused call counted nothing: one call, plus this one, fit in 2


def test_the_deadline_holds_through_a_proxy(monkeypatch):
    """Guards the watchdog on requests' proxy path (`HTTPAdapter.proxy_manager_for`): with
    HTTP_PROXY set, requests sends through a ProxyManager, not the adapter's own pools."""
    proxy = next(raw_server(drip_headers))  # a proxy that answers a byte at a time
    monkeypatch.setenv("HTTP_PROXY", proxy)
    monkeypatch.setenv("NO_PROXY", "")
    http_ = HttpClient(timeout_seconds=1, deadline_seconds=1, retry=RetryPolicy(0))
    started = time.monotonic()

    with pytest.raises(UpstreamUnavailableError, match="gave no answer within 1 s"):
        http_.get_json("http://api.example.com/data")

    assert time.monotonic() - started < 2.5


def test_every_pool_a_session_can_use_is_watched():
    with HttpClient()._sessions.lend() as session:
        adapter = session.get_adapter("https://api.example.com")
        managers = [adapter.poolmanager, adapter.proxy_manager_for("http://proxy.example:3128")]  # type: ignore[attr-defined]

    for manager in managers:
        for pool in manager.pool_classes_by_scheme.values():
            assert issubclass(pool.ConnectionCls, transport._Watched)


def drip_tls_handshake(conn: socket.socket) -> None:
    conn.sendall(b"\x16\x03\x03\x40\x00")  # a TLS handshake record promising 16 KiB...
    for _ in range(100):
        time.sleep(0.2)
        conn.sendall(b"\x02")  # ...sent a byte at a time


def test_the_deadline_holds_through_a_tls_handshake_a_byte_at_a_time():
    """Guards the connect timeout cut to the time left: Python bounds a whole TLS handshake by the
    socket timeout ("the maximum total duration of the handshake", ssl docs, since 3.5), so this
    passes without the watchdog too."""
    url = next(raw_server(drip_tls_handshake)).replace("http://", "https://")
    http_ = HttpClient(timeout_seconds=1, deadline_seconds=1, retry=RetryPolicy(0))
    started = time.monotonic()

    with pytest.raises(UpstreamUnavailableError, match="gave no answer within 1 s"):
        http_.get_json(url)

    assert time.monotonic() - started < 2.5


def test_the_deadline_holds_through_a_proxy_tunnel_answered_a_byte_at_a_time(monkeypatch):
    """Guards the watchdog's registration at connect: an HTTPS request through a proxy first opens
    a tunnel (CONNECT), whose answer is read line by line before any request is sent."""
    proxy = next(raw_server(drip_headers))
    monkeypatch.setenv("HTTPS_PROXY", proxy)
    monkeypatch.setenv("NO_PROXY", "")
    http_ = HttpClient(timeout_seconds=1, deadline_seconds=1, retry=RetryPolicy(0))
    started = time.monotonic()

    with pytest.raises(UpstreamUnavailableError, match="gave no answer within 1 s"):
        http_.get_json("https://api.example.com/data")

    assert time.monotonic() - started < 2.5


class GzipBombHandler(BaseHTTPRequestHandler):
    body = gzip.compress(b"[" + b" " * (50 * 1024 * 1024) + b"]", compresslevel=9)  # ~50 KB

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(self.body)

    def log_message(self, *_: object) -> None:
        pass


def test_a_body_larger_than_allowed_once_decoded_is_refused():
    url = next(serve(GzipBombHandler))

    with pytest.raises(InvalidResponseError, match=r"answered more than 1,048,576 bytes"):
        HttpClient(max_response_bytes=1024 * 1024, retry=RetryPolicy(0)).get_json(url)


def test_max_response_bytes_must_be_at_least_one():
    with pytest.raises(ValueError, match="max_response_bytes must be at least 1"):
        HttpClient(max_response_bytes=0)


DEEP = b"[" * 200_000  # a few hundred KB, nested past Python's recursion limit


@responses.activate
def test_json_nested_too_deeply_is_an_invalid_response_not_a_crash():
    responses.get(URL, body=DEEP, content_type="application/json")

    with pytest.raises(InvalidResponseError, match="did not answer with JSON"):
        client().get_json(URL)


@responses.activate
def test_a_charset_python_does_not_know_does_not_break_the_answer():
    responses.get(URL, body=b'{"results": []}', content_type="application/json; charset=x-bogus")

    assert client().get_json(URL) == {"results": []}


@responses.activate
def test_a_failure_in_a_charset_python_does_not_know_is_still_reported():
    responses.get(
        URL, status=400, body=b'{"reason": "bad"}', content_type="application/json; charset=x-bogus"
    )

    with pytest.raises(UpstreamRejectedError) as raised:
        client(error_reason=reason_from_json).get_json(URL)

    assert str(raised.value) == "api.example.com/data answered 400 (Bad Request): bad"
    assert raised.value.body_excerpt == '{"reason": "bad"}'


def test_a_failed_response_with_json_nested_too_deeply_reads_as_none():
    assert FailedResponse(400, {}, DEEP.decode()).json() is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("°C", "°C"),
        ("a\u0000b", "a\\x00b"),
        ("\ud800", "\\ud800"),
        ("two\nlines", "two\\nlines"),
        ("x" * 100, "x" * 79 + "…"),
    ],
)
def test_printable_makes_upstream_text_safe_to_show_and_store(text, expected):
    assert printable(text) == expected


@pytest.mark.parametrize("reason", ["bad\u0000input", "bad \ud800 input"])
@responses.activate
def test_leaves_out_a_reason_with_a_nul_or_a_lone_surrogate(reason):
    responses.get(
        URL, status=400, body=json.dumps({"reason": reason}), content_type="application/json"
    )

    with pytest.raises(UpstreamRejectedError) as raised:
        client(error_reason=reason_from_json).get_json(URL)

    assert str(raised.value) == "api.example.com/data answered 400 (Bad Request)"


class RecordingHandler(BaseHTTPRequestHandler):
    """Answers `{}` and remembers every header each request carried."""

    seen: ClassVar[list[dict[str, str]]] = []

    def do_GET(self) -> None:
        self.seen.append({k.lower(): v for k, v in self.headers.items()})
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *_: object) -> None:
        pass


def redirecting_to(target: str) -> type[BaseHTTPRequestHandler]:
    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith("/data"):
                self.send_response(302)
                self.send_header("Location", target)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:  # the same server's other path: a same-origin target
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        def log_message(self, *_: object) -> None:
            pass

    return Redirect


def test_a_redirect_to_another_host_is_refused_and_takes_no_header_there():
    RecordingHandler.seen = []
    other = next(serve(RecordingHandler)).replace("127.0.0.1", "localhost")  # another origin
    api = next(serve(redirecting_to(other)))

    with pytest.raises(InvalidResponseError, match="redirected to another host"):
        client().get_json(api, headers={"x-api-key": "SECRET-KEY"})

    assert RecordingHandler.seen == []


def test_a_redirect_on_the_same_origin_is_followed():
    api = next(serve(redirecting_to("/moved")))

    assert client().get_json(api, headers={"x-api-key": "k"}) == {}


@responses.activate
def test_a_redirect_from_https_down_to_http_is_never_followed():
    responses.get(URL, status=301, headers={"Location": "http://api.example.com/data"})
    responses.get("http://api.example.com/data", json={})

    with pytest.raises(InvalidResponseError, match="redirected to another host"):
        client().get_json(URL, headers={"x-api-key": "SECRET-KEY"})

    assert [call.request.url for call in responses.calls] == [URL]


@responses.activate
def test_a_redirect_loop_ends():
    responses.get(URL, status=302, headers={"Location": URL})

    with pytest.raises(InvalidResponseError, match="redirected more than 5 times"):
        client().get_json(URL)

    assert len(responses.calls) == 6


@responses.activate
def test_a_3xx_without_a_location_is_a_rejection_not_an_answer():
    responses.get(URL, status=302, json={"looks": "like data"})

    with pytest.raises(UpstreamRejectedError, match=r"answered 302 \(Found\)"):
        client().get_json(URL)
