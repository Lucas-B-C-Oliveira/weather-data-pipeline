import pytest
import requests
import responses
from responses.registries import OrderedRegistry

from weather_pipeline import http_client
from weather_pipeline.errors import ConnectorError
from weather_pipeline.http_client import JsonHttpClient

URL = "https://api.example.com/data"


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch):
    monkeypatch.setattr(http_client, "BACKOFF_FACTOR_SECONDS", 0)


@pytest.fixture
def client() -> JsonHttpClient:
    return JsonHttpClient(timeout_seconds=1, max_retries=2)


@pytest.mark.parametrize("status", [429, 503])
@responses.activate(registry=OrderedRegistry)
def test_retries_transient_failures(client, status):
    responses.get(URL, status=status)
    responses.get(URL, json={"ok": True})

    assert client.get_json(URL, params={}) == {"ok": True}
    assert len(responses.calls) == 2


@responses.activate
def test_reports_the_api_reason_when_retries_run_out(client):
    responses.get(URL, status=429, json={"reason": "Daily API request limit exceeded."})

    with pytest.raises(ConnectorError, match="Daily API request limit exceeded"):
        client.get_json(URL, params={})
    assert len(responses.calls) == 3


@responses.activate
def test_does_not_retry_a_bad_request(client):
    responses.get(URL, status=400, json={"reason": "Invalid latitude"})

    with pytest.raises(ConnectorError, match="Invalid latitude"):
        client.get_json(URL, params={})
    assert len(responses.calls) == 1


@responses.activate
def test_translates_network_errors(client):
    responses.get(URL, body=requests.ConnectionError("connection refused"))

    with pytest.raises(ConnectorError, match="Could not reach"):
        client.get_json(URL, params={})


@responses.activate
def test_rejects_a_body_that_is_not_json(client):
    responses.get(URL, body="<html>")

    with pytest.raises(ConnectorError, match="did not answer with JSON"):
        client.get_json(URL, params={})
