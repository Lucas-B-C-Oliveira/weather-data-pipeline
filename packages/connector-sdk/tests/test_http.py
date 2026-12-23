import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus

import pytest
import requests
import responses
from requests.auth import HTTPBasicAuth

from connector_sdk import (
    CallBudget,
    HttpClient,
    InvalidRequestError,
    InvalidResponseError,
    Quota,
    QuotaExhaustedError,
    RetryPolicy,
    UpstreamRejectedError,
    UpstreamUnavailableError,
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

    monkeypatch.setattr(http._session, "get", refuse)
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


def test_sizes_its_connection_pool_for_the_threads_that_share_it():
    http = client(pool_maxsize=40)

    for scheme in ("https://", "http://"):
        adapter = http._session.get_adapter(f"{scheme}api.example.com")
        assert adapter._pool_maxsize == 40  # type: ignore[attr-defined]


@pytest.mark.parametrize("option", [{"pool_maxsize": 0}, {"max_concurrent_requests": 0}])
def test_refuses_a_pool_or_a_concurrency_below_one(option):
    with pytest.raises(ValueError, match="at least 1"):
        client(**option)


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
        response = requests.Response()
        response.status_code = 200
        response._content = b"{}"
        return response

    monkeypatch.setattr(http._session, "get", slow_get)
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(lambda _: http.get_json(URL), range(16))) == [{}] * 16

    assert most == 2


def test_closes_its_connections_when_asked_or_when_the_with_block_ends(monkeypatch):
    closed: list[bool] = []
    http = client()
    monkeypatch.setattr(http._session, "close", lambda: closed.append(True))

    with http as same:
        assert same is http
    http.close()

    assert closed == [True, True]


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


def reason_from_json(response: requests.Response) -> str | None:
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
