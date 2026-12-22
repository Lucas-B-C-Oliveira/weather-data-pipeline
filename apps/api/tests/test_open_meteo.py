from datetime import datetime, timedelta
from typing import Any

import pytest
import responses
from connector_sdk import ConnectorError, HttpClient, RetryPolicy

from tests.conftest import LONDON, OBSERVED_AT, TOKYO
from weather.collect.connectors.open_meteo import (
    FORECAST_URL,
    GEOCODING_URL,
    OpenMeteoGeocoder,
    OpenMeteoWeatherProvider,
)
from weather.models import City, WeatherReading

NOW = OBSERVED_AT + timedelta(minutes=5)


@pytest.fixture
def http_client() -> HttpClient:
    return HttpClient(timeout_seconds=1, retry=RetryPolicy(max_retries=0))


@pytest.fixture
def provider(http_client) -> OpenMeteoWeatherProvider:
    return OpenMeteoWeatherProvider(http_client, clock=lambda: NOW)


@pytest.fixture
def geocoder(http_client) -> OpenMeteoGeocoder:
    return OpenMeteoGeocoder(http_client)


def forecast(
    city: City = TOKYO,
    *,
    observed_at: datetime = OBSERVED_AT,
    wind_unit: str = "m/s",
    **current: Any,
) -> dict[str, Any]:
    """An Open-Meteo answer for one city, as valid as a real one unless told otherwise."""
    return {
        # Open-Meteo answers for its grid cell's centre, a little off the requested point.
        "latitude": city.latitude + 0.02,
        "longitude": city.longitude - 0.03,
        "current_units": {
            "temperature_2m": "°C",
            "relative_humidity_2m": "%",
            "wind_speed_10m": wind_unit,
        },
        "current": {
            "time": int(observed_at.timestamp()),
            "temperature_2m": 15.0,
            "relative_humidity_2m": 60,
            "wind_speed_10m": 3.0,
            **current,
        },
    }


@responses.activate
def test_fetches_every_city_in_one_request(provider):
    responses.get(FORECAST_URL, json=[forecast(TOKYO), forecast(LONDON, temperature_2m=12.0)])

    collection = provider.fetch_current([TOKYO, LONDON])

    assert [(r.city.name, r.temperature_c) for r in collection.readings] == [
        ("Tokyo", 15.0),
        ("London", 12.0),
    ]
    assert len(responses.calls) == 1
    params = responses.calls[0].request.params
    assert params["latitude"] == "35.6895,51.5074"
    assert params["wind_speed_unit"] == "ms"
    assert params["timeformat"] == "unixtime"


@responses.activate
def test_reads_the_bare_object_returned_for_one_city(provider):
    responses.get(FORECAST_URL, json=forecast())

    collection = provider.fetch_current([TOKYO])

    assert collection.readings == [WeatherReading(TOKYO, OBSERVED_AT, 15.0, 60, 3.0)]
    assert collection.readings[0].observed_at.utcoffset() is not None


@pytest.mark.parametrize(
    "invalid_forecast",
    [
        pytest.param(forecast(wind_unit="km/h"), id="unit changed"),
        pytest.param(forecast(temperature_2m=None), id="value missing"),
        pytest.param(forecast(relative_humidity_2m=140), id="humidity above 100%"),
        pytest.param(forecast(temperature_2m=71.5), id="temperature never recorded on Earth"),
        pytest.param(forecast(wind_speed_10m=-1), id="negative wind"),
        pytest.param({}, id="schema changed"),
        pytest.param(forecast(LONDON), id="answer for another place"),
        pytest.param(forecast(observed_at=NOW - timedelta(hours=5)), id="stale reading"),
        pytest.param(forecast(observed_at=NOW + timedelta(hours=2)), id="reading from the future"),
    ],
)
@responses.activate
def test_reports_an_invalid_city_without_discarding_the_others(provider, invalid_forecast):
    responses.get(FORECAST_URL, json=[invalid_forecast, forecast(LONDON)])

    collection = provider.fetch_current([TOKYO, LONDON])

    assert [r.city.name for r in collection.readings] == ["London"]
    assert [f.city for f in collection.failures] == ["Tokyo"]
    assert "Open-Meteo" in collection.failures[0].reason


@responses.activate
def test_explains_which_field_was_invalid(provider):
    responses.get(FORECAST_URL, json=forecast(temperature_2m=71.5))

    reason = provider.fetch_current([TOKYO]).failures[0].reason

    assert "current.temperature_2m: Input should be less than or equal to 60" in reason


@responses.activate
def test_rejects_a_response_missing_cities(provider):
    responses.get(FORECAST_URL, json=[forecast()])

    with pytest.raises(ConnectorError, match="Asked Open-Meteo for 2 cities, got 1"):
        provider.fetch_current([TOKYO, LONDON])


def test_asks_nothing_for_no_city(provider):
    assert provider.fetch_current([]).readings == []


@responses.activate
def test_finds_places_by_name(geocoder):
    match = {"name": "Lisbon", "latitude": 38.71667, "longitude": -9.13333, "country_code": "PT"}
    responses.get(GEOCODING_URL, json={"results": [match]})

    assert geocoder.search("lisbon", limit=1) == [City("Lisbon", 38.71667, -9.13333, "PT")]
    assert responses.calls[0].request.params == {"name": "lisbon", "count": "1"}


@responses.activate
def test_finds_nothing_for_an_unknown_name(geocoder):
    responses.get(GEOCODING_URL, json={"generationtime_ms": 0.1})

    assert geocoder.search("Xanadu Prime", limit=1) == []


@responses.activate
def test_rejects_an_unexpected_geocoding_response(geocoder):
    responses.get(GEOCODING_URL, json={"results": [{"name": "Lisbon"}]})

    with pytest.raises(ConnectorError, match="Unexpected response"):
        geocoder.search("Lisbon", limit=1)
