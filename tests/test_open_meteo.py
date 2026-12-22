from datetime import UTC, datetime
from typing import Any

import pytest
import responses

from weather_pipeline.connectors.open_meteo import (
    FORECAST_URL,
    GEOCODING_URL,
    OpenMeteoGeocoder,
    OpenMeteoWeatherConnector,
)
from weather_pipeline.errors import CityNotFoundError, ConnectorError
from weather_pipeline.http_client import JsonHttpClient
from weather_pipeline.models import City, WeatherReading

TOKYO = City("Tokyo", 35.6762, 139.6503)
LONDON = City("London", 51.5074, -0.1278)


@pytest.fixture
def http_client() -> JsonHttpClient:
    return JsonHttpClient(timeout_seconds=1, max_retries=0)


@pytest.fixture
def connector(http_client) -> OpenMeteoWeatherConnector:
    return OpenMeteoWeatherConnector(http_client)


@pytest.fixture
def geocoder(http_client) -> OpenMeteoGeocoder:
    return OpenMeteoGeocoder(http_client)


def forecast(*, wind_unit: str = "m/s", **current: Any) -> dict[str, Any]:
    return {
        "current_units": {
            "temperature_2m": "°C",
            "relative_humidity_2m": "%",
            "wind_speed_10m": wind_unit,
        },
        "current": {
            "time": "2026-01-15T12:00",
            "temperature_2m": 15.0,
            "relative_humidity_2m": 60,
            "wind_speed_10m": 3.0,
            **current,
        },
    }


@responses.activate
def test_fetches_every_city_in_one_request(connector):
    responses.get(FORECAST_URL, json=[forecast(), forecast(temperature_2m=12.0)])

    readings = connector.fetch_current([TOKYO, LONDON])

    assert [(reading.city, reading.temperature_c) for reading in readings] == [
        ("Tokyo", 15.0),
        ("London", 12.0),
    ]
    assert len(responses.calls) == 1
    params = responses.calls[0].request.params
    assert params["latitude"] == "35.6762,51.5074"
    assert params["wind_speed_unit"] == "ms"


@responses.activate
def test_accepts_the_bare_object_returned_for_a_single_city(connector):
    responses.get(FORECAST_URL, json=forecast())

    observed_at = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    assert connector.fetch_current([TOKYO]) == [WeatherReading("Tokyo", observed_at, 15.0, 60, 3.0)]


@pytest.mark.parametrize(
    "invalid_forecast",
    [
        pytest.param(forecast(wind_unit="km/h"), id="unit changed"),
        pytest.param(forecast(temperature_2m=None), id="value missing"),
        pytest.param(forecast(relative_humidity_2m=140), id="value impossible"),
        pytest.param({}, id="schema changed"),
    ],
)
@responses.activate
def test_an_invalid_city_does_not_discard_the_others(connector, invalid_forecast):
    responses.get(FORECAST_URL, json=[invalid_forecast, forecast()])

    readings = connector.fetch_current([TOKYO, LONDON])

    assert [reading.city for reading in readings] == ["London"]


@responses.activate
def test_rejects_a_response_with_missing_cities(connector):
    responses.get(FORECAST_URL, json=[forecast()])

    with pytest.raises(ConnectorError, match="Asked for 2 forecasts, received 1"):
        connector.fetch_current([TOKYO, LONDON])


@responses.activate
def test_locates_a_city_by_name(geocoder):
    match = {"name": "Lisbon", "latitude": 38.72509, "longitude": -9.1498, "country": "Portugal"}
    responses.get(GEOCODING_URL, json={"results": [match]})

    assert geocoder.locate("lisbon") == City("Lisbon", 38.72509, -9.1498)


@responses.activate
def test_reports_an_unknown_city(geocoder):
    responses.get(GEOCODING_URL, json={"generationtime_ms": 0.1})

    with pytest.raises(CityNotFoundError, match="Atlantis"):
        geocoder.locate("Atlantis")
