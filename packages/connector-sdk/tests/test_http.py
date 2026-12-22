import logging

import pytest
import requests
import responses
from requests.auth import HTTPBasicAuth

from connector_sdk import (
    HttpClient,
    InvalidResponseError,
    RetryPolicy,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)

URL = "https://api.example.com/data"


def client(max_retries: int = 0, **options) -> HttpClient:
    return HttpClient(
        timeout_seconds=1, retry=RetryPolicy(max_retries, backoff_seconds=0), **options
    )


@responses.activate
def test_returns_the_json_body():
    responses.get(URL, json={"ok": True})

    assert client().get_json(URL, {"q": "x"}) == {"ok": True}
    assert responses.calls[0].request.params == {"q": "x"}


@responses.activate
def test_retries_transient_failures_and_honours_retry_after():
    responses.get(URL, status=503)
    responses.get(URL, status=429, headers={"Retry-After": "0"})
    responses.get(URL, json={"ok": True})

    assert client(max_retries=2).get_json(URL) == {"ok": True}
    assert len(responses.calls) == 3


@responses.activate
def test_gives_up_after_the_last_retry_as_unavailable():
    responses.get(URL, status=503)

    with pytest.raises(UpstreamUnavailableError, match="answered 503"):
        client(max_retries=1).get_json(URL)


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
    failure.args = (f"HTTPSConnectionPool(host='api.example.com'): Max retries: {URL}?q=secret",)
    responses.get(URL, body=failure)

    with caplog.at_level(logging.INFO), pytest.raises(UpstreamUnavailableError) as raised:
        client().get_json(URL, {"q": "secret"})

    assert str(raised.value) == f"Could not reach api.example.com: {reason}"
    assert "secret" not in caplog.text


@responses.activate
def test_says_how_many_retries_failed():
    responses.get(URL, body=requests.ConnectionError("refused"))

    with pytest.raises(UpstreamUnavailableError) as raised:
        client(max_retries=2).get_json(URL)

    assert str(raised.value).endswith("connection failed (after 2 retries)")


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
def test_logs_every_call(caplog):
    responses.get(URL, json={})

    with caplog.at_level(logging.INFO, logger="connector_sdk.http"):
        client().get_json(URL)

    assert "GET https://api.example.com/data → 200" in caplog.text


@responses.activate
def test_hands_back_headers_and_final_url_when_asked():
    responses.get(
        URL, json=[1], headers={"Link": '<https://api.example.com/data?page=2>; rel="next"'}
    )

    response = client().get_json_response(URL, {"page": 1})

    assert response.body == [1]
    assert response.headers["link"].endswith('rel="next"')
    assert response.url == f"{URL}?page=1"
