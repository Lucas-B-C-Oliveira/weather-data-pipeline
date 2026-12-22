import pytest
import requests
import responses

from weather.collect.connectors.http import USER_AGENT, JsonHttpClient
from weather.errors import ConnectorError

URL = "https://api.example.com/data"


@responses.activate
def test_retries_transient_failures():
    responses.get(URL, status=503)
    responses.get(URL, status=429, headers={"Retry-After": "0"})
    responses.get(URL, json={"ok": True})

    client = JsonHttpClient(timeout_seconds=1, max_retries=2)

    assert client.get_json(URL, {}) == {"ok": True}
    assert len(responses.calls) == 3


@responses.activate
def test_does_not_retry_a_client_error():
    responses.get(URL, status=400, body="latitude is required")

    client = JsonHttpClient(timeout_seconds=1, max_retries=3)

    with pytest.raises(ConnectorError, match="answered 400: latitude is required"):
        client.get_json(URL, {})
    assert len(responses.calls) == 1


@responses.activate
def test_gives_up_after_the_last_retry():
    responses.get(URL, status=503)

    with pytest.raises(ConnectorError, match="answered 503"):
        JsonHttpClient(timeout_seconds=1, max_retries=1).get_json(URL, {})


@responses.activate
def test_reports_an_unreachable_host():
    responses.get(URL, body=requests.ConnectionError("refused"))

    with pytest.raises(ConnectorError, match="Could not reach"):
        JsonHttpClient(timeout_seconds=1, max_retries=0).get_json(URL, {})


@responses.activate
def test_reports_a_body_that_is_not_json():
    responses.get(URL, body="<html>")

    with pytest.raises(ConnectorError, match="did not answer with JSON"):
        JsonHttpClient(timeout_seconds=1, max_retries=0).get_json(URL, {})


@responses.activate
def test_identifies_itself():
    responses.get(URL, json={})

    JsonHttpClient(timeout_seconds=1, max_retries=0).get_json(URL, {})

    assert responses.calls[0].request.headers["User-Agent"] == USER_AGENT
