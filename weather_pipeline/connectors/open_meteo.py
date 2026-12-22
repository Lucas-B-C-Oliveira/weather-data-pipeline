"""Open-Meteo connectors: current weather and geocoding (https://open-meteo.com)."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from weather_pipeline.errors import CityNotFoundError, ConnectorError
from weather_pipeline.http_client import JsonHttpClient
from weather_pipeline.models import City, WeatherReading

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

logger = logging.getLogger(__name__)


# The models below are the contract with the API. A missing field, an impossible value or a
# changed unit fails validation here instead of silently corrupting the output.


class CurrentUnits(BaseModel):
    temperature_2m: Literal["°C"]
    relative_humidity_2m: Literal["%"]
    wind_speed_10m: Literal["m/s"]


class CurrentWeather(BaseModel):
    time: datetime
    temperature_2m: float
    relative_humidity_2m: float = Field(ge=0, le=100)
    wind_speed_10m: float = Field(ge=0)


class ForecastPayload(BaseModel):
    current_units: CurrentUnits
    current: CurrentWeather


class GeocodingMatch(BaseModel):
    name: str
    latitude: float
    longitude: float


class GeocodingPayload(BaseModel):
    # The API omits this field when nothing matches.
    results: list[GeocodingMatch] = []


class OpenMeteoWeatherConnector:
    def __init__(self, http_client: JsonHttpClient) -> None:
        self._http_client = http_client

    def fetch_current(self, cities: Sequence[City]) -> list[WeatherReading]:
        payloads = self._request_forecasts(cities)
        readings = (
            _parse_reading(city, payload) for city, payload in zip(cities, payloads, strict=True)
        )
        return [reading for reading in readings if reading is not None]

    def _request_forecasts(self, cities: Sequence[City]) -> list[Any]:
        """Fetch every city in a single request, which spares the API's rate limit."""
        response = self._http_client.get_json(
            FORECAST_URL,
            params={
                "latitude": ",".join(str(city.latitude) for city in cities),
                "longitude": ",".join(str(city.longitude) for city in cities),
                "current": ",".join(CurrentUnits.model_fields),
                # The default is km/h.
                "wind_speed_unit": "ms",
            },
        )
        # The API answers with a list for many locations, but with a bare object for one.
        payloads = response if isinstance(response, list) else [response]
        if len(payloads) != len(cities):
            raise ConnectorError(f"Asked for {len(cities)} forecasts, received {len(payloads)}")
        return payloads


class OpenMeteoGeocoder:
    def __init__(self, http_client: JsonHttpClient) -> None:
        self._http_client = http_client

    def locate(self, city_name: str) -> City:
        response = self._http_client.get_json(GEOCODING_URL, params={"name": city_name, "count": 1})
        try:
            matches = GeocodingPayload.model_validate(response).results
        except ValidationError as error:
            raise ConnectorError(f"Unexpected geocoding response: {error}") from error

        if not matches:
            raise CityNotFoundError(f"City not found: {city_name}")
        best_match = matches[0]
        return City(best_match.name, best_match.latitude, best_match.longitude)


def _parse_reading(city: City, payload: Any) -> WeatherReading | None:
    """Convert one payload, or log and skip it so a bad city never discards the good ones."""
    try:
        current = ForecastPayload.model_validate(payload).current
    except ValidationError as error:
        logger.warning("Skipping %s, invalid forecast: %s", city.name, error)
        return None

    return WeatherReading(
        city=city.name,
        # The API reports GMT without an offset unless a timezone is requested.
        observed_at=current.time.replace(tzinfo=UTC),
        temperature_c=current.temperature_2m,
        humidity_percent=current.relative_humidity_2m,
        wind_speed_ms=current.wind_speed_10m,
    )
