"""Open-Meteo adapters: current weather and geocoding (https://open-meteo.com). No API key needed.

The pydantic models below are the contract with the API. A missing field, an impossible value or a
changed unit fails validation here, so bad data is reported instead of silently exported.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from weather.collect.connectors.http import JsonHttpClient
from weather.errors import ConnectorError
from weather.models import City, CityFailure, Collection, WeatherReading

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"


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
    country_code: str | None = None


class GeocodingPayload(BaseModel):
    # The API leaves this field out when nothing matches.
    results: list[GeocodingMatch] = []


class OpenMeteoWeatherProvider:
    """Adapts Open-Meteo's forecast API to the `WeatherProvider` port."""

    def __init__(self, http_client: JsonHttpClient) -> None:
        self._http_client = http_client

    def fetch_current(self, cities: Sequence[City]) -> Collection:
        if not cities:
            return Collection()

        readings: list[WeatherReading] = []
        failures: list[CityFailure] = []
        for city, payload in zip(cities, self._request_forecasts(cities), strict=True):
            try:
                readings.append(_to_reading(city, payload))
            except ValidationError as error:
                # One bad city must not discard the good ones.
                reason = f"Invalid response from Open-Meteo: {error.error_count()} field(s) failed"
                failures.append(CityFailure(city.name, reason))
        return Collection(readings, failures)

    def _request_forecasts(self, cities: Sequence[City]) -> list[Any]:
        """Fetch every city in a single request, which spares the API's rate limit."""
        response = self._http_client.get_json(
            FORECAST_URL,
            params={
                "latitude": ",".join(str(city.latitude) for city in cities),
                "longitude": ",".join(str(city.longitude) for city in cities),
                "current": ",".join(CurrentUnits.model_fields),
                "wind_speed_unit": "ms",  # The default is km/h.
                "timeformat": "unixtime",  # Unambiguous UTC instants instead of naive local times.
            },
        )
        # The API answers with a list for many locations but with a bare object for one.
        payloads = response if isinstance(response, list) else [response]
        if len(payloads) != len(cities):
            raise ConnectorError(f"Asked Open-Meteo for {len(cities)} cities, got {len(payloads)}")
        return payloads


class OpenMeteoGeocoder:
    """Adapts Open-Meteo's geocoding API to the `Geocoder` port."""

    def __init__(self, http_client: JsonHttpClient) -> None:
        self._http_client = http_client

    def search(self, name: str, limit: int) -> list[City]:
        response = self._http_client.get_json(GEOCODING_URL, params={"name": name, "count": limit})
        try:
            matches = GeocodingPayload.model_validate(response).results
        except ValidationError as error:
            raise ConnectorError(
                f"Unexpected response from Open-Meteo geocoding: {error}"
            ) from error
        return [
            City(match.name, match.latitude, match.longitude, match.country_code)
            for match in matches
        ]


def _to_reading(city: City, payload: Any) -> WeatherReading:
    current = ForecastPayload.model_validate(payload).current
    return WeatherReading(
        city=city,
        observed_at=current.time,
        temperature_c=current.temperature_2m,
        humidity_percent=current.relative_humidity_2m,
        wind_speed_mps=current.wind_speed_10m,
    )
