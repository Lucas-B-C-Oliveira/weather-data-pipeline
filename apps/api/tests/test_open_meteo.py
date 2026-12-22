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
    "unusable_forecast",
    [
        pytest.param(forecast(temperature_2m=None), id="value missing"),
        pytest.param(forecast(temperature_2m="hot"), id="value of the wrong type"),
        pytest.param(forecast(wind_unit="furlongs/fortnight"), id="unknown unit"),
        pytest.param({}, id="schema changed"),
    ],
)
@responses.activate
def test_reports_an_unusable_city_without_discarding_the_others(provider, unusable_forecast):
    responses.get(FORECAST_URL, json=[unusable_forecast, forecast(LONDON)])

    collection = provider.fetch_current([TOKYO, LONDON])

    assert [r.city.name for r in collection.readings] == ["London"]
    assert [f.city for f in collection.failures] == ["Tokyo"]
    assert "Open-Meteo" in collection.failures[0].reason


@responses.activate
def test_explains_which_field_was_unusable(provider):
    responses.get(FORECAST_URL, json=forecast(temperature_2m="hot"))

    reason = provider.fetch_current([TOKYO]).failures[0].reason

    assert "current.temperature_2m: Input should be a valid number" in reason


@pytest.mark.parametrize(
    ("suspect_forecast", "issue"),
    [
        pytest.param(forecast(relative_humidity_2m=140), "Humidity 140 %", id="humidity"),
        pytest.param(forecast(temperature_2m=71.5), "Temperature 71.5 °C", id="temperature"),
        pytest.param(forecast(wind_speed_10m=-1), "Wind speed -1 m/s", id="negative wind"),
        pytest.param(forecast(LONDON), "km away from the city", id="another place"),
        pytest.param(forecast(observed_at=NOW - timedelta(hours=5)), "older than", id="stale"),
        pytest.param(forecast(observed_at=NOW + timedelta(hours=2)), "in the future", id="future"),
    ],
)
@responses.activate
def test_keeps_a_suspect_reading_and_says_why(provider, suspect_forecast, issue):
    responses.get(FORECAST_URL, json=suspect_forecast)

    collection = provider.fetch_current([TOKYO])

    assert collection.failures == []
    (reading,) = collection.readings
    assert len(reading.issues) == 1
    assert issue in reading.issues[0]


@responses.activate
def test_a_plausible_reading_has_no_issue(provider):
    responses.get(FORECAST_URL, json=forecast())

    assert provider.fetch_current([TOKYO]).readings[0].issues == ()


@pytest.mark.parametrize(
    ("units", "values", "expected"),
    [
        pytest.param(("°F", "km/h"), (59.0, 18.0), (15.0, 5.0), id="°F and km/h"),
        pytest.param(("°C", "kn"), (15.0, 10.0), (15.0, 5.14), id="knots"),
    ],
)
@responses.activate
def test_converts_other_known_units(provider, units, values, expected):
    payload = forecast(temperature_2m=values[0], wind_speed_10m=values[1])
    payload["current_units"].update(temperature_2m=units[0], wind_speed_10m=units[1])
    responses.get(FORECAST_URL, json=payload)

    reading = provider.fetch_current([TOKYO]).readings[0]

    assert (round(reading.temperature_c, 2), round(reading.wind_speed_mps, 2)) == expected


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
