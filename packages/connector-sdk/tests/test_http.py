import logging

import pytest
import requests
import responses
from requests.auth import HTTPBasicAuth

from connector_sdk import (
    CallBudget,
    HttpClient,
    InvalidResponseError,
    Quota,
    QuotaExhaustedError,
    RetryPolicy,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)

URL = "https://api.example.com/data"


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

    with pytest.raises(UpstreamRejectedError, match=f"answered {status}: latitude is required"):
        client(max_retries=3).get_json(URL)
    assert len(responses.calls) == 1


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (requests.ConnectionError("refused"), "connection failed"),
        (requests.exceptions.ProxyError("refused"), "the proxy refused the connection"),
        (requests.ConnectTimeout("slow"), "timed out"),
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
def test_reports_a_body_that_is_not_json():
    responses.get(URL, body="<html>")

    with pytest.raises(InvalidResponseError, match="did not answer with JSON"):
        client().get_json(URL)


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
def test_hands_back_headers_and_final_url_when_asked():
    responses.get(
        URL, json=[1], headers={"Link": '<https://api.example.com/data?page=2>; rel="next"'}
    )

    response = client().get_json_response(URL, {"page": 1})

    assert response.body == [1]
    assert response.headers["link"].endswith('rel="next"')
    assert response.url == f"{URL}?page=1"
