"""Open-Meteo connector: current weather and geocoding (https://open-meteo.com). No API key needed.

HTTP concerns (timeouts, retries, rate limits, logs) belong to the connector SDK. This module owns
what is specific to Open-Meteo: its URLs and parameters, the contract its responses must meet, and
their conversion to this project's models.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from connector_sdk import HttpClient, InvalidResponseError, RetryPolicy
from pydantic import BaseModel, Field, ValidationError

from weather.collect.quality import find_issues
from weather.models import City, CityFailure, Collection, WeatherReading

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

# The free tier allows 600 calls a minute; staying at 5 a second leaves room for other clients.
MAX_REQUESTS_PER_SECOND = 5
USER_AGENT = "weather-api/1.0"

# Units are requested as °C, % and m/s. If the API ever answers in another unit it knows, the value
# is converted; an unknown unit makes the reading unusable.
TEMPERATURE_TO_CELSIUS = {"°C": lambda v: v, "°F": lambda v: (v - 32) * 5 / 9}
WIND_SPEED_TO_MPS = {
    "m/s": lambda v: v,
    "km/h": lambda v: v / 3.6,
    "mp/h": lambda v: v * 0.44704,
    "mph": lambda v: v * 0.44704,
    "kn": lambda v: v * 0.514444,
}


def create_http_client(timeout_seconds: float, max_retries: int) -> HttpClient:
    """An SDK client tuned to Open-Meteo's limits."""
    return HttpClient(
        timeout_seconds=timeout_seconds,
        retry=RetryPolicy(max_retries=max_retries),
        max_requests_per_second=MAX_REQUESTS_PER_SECOND,
        user_agent=USER_AGENT,
    )


# The models below are the contract with the API: a missing field or a wrong type makes a reading
# unusable. Whether the values are plausible is a separate question, answered by `quality.py`.


class CurrentUnits(BaseModel):
    temperature_2m: str
    relative_humidity_2m: Literal["%"]
    wind_speed_10m: str


class CurrentWeather(BaseModel):
    time: datetime
    temperature_2m: float
    relative_humidity_2m: float
    wind_speed_10m: float


class ForecastPayload(BaseModel):
    latitude: float
    longitude: float
    current_units: CurrentUnits
    current: CurrentWeather


class GeocodingMatch(BaseModel):
    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    country_code: str | None = None


class GeocodingPayload(BaseModel):
    # The API leaves this field out when nothing matches.
    results: list[GeocodingMatch] = []


def _utc_now() -> datetime:
    return datetime.now(UTC)


class OpenMeteoWeatherProvider:
    """Adapts Open-Meteo's forecast API to the `WeatherProvider` port."""

    def __init__(self, http_client: HttpClient, clock: Callable[[], datetime] = _utc_now) -> None:
        self._http_client = http_client
        self._clock = clock

    def fetch_current(self, cities: Sequence[City]) -> Collection:
        if not cities:
            return Collection()

        readings: list[WeatherReading] = []
        failures: list[CityFailure] = []
        for city, payload in zip(cities, self._request_forecasts(cities), strict=True):
            # One unusable answer must not discard the others.
            try:
                readings.append(self._to_reading(city, payload))
            except ValidationError as error:
                reason = f"Invalid response from Open-Meteo: {_describe(error)}"
                failures.append(CityFailure(city.name, reason))
            except InvalidResponseError as error:
                failures.append(CityFailure(city.name, str(error)))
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
            raise InvalidResponseError(
                f"Asked Open-Meteo for {len(cities)} cities, got {len(payloads)}"
            )
        return payloads

    def _to_reading(self, city: City, payload: Any) -> WeatherReading:
        """A reading in our units, flagged with every reason to doubt it."""
        forecast = ForecastPayload.model_validate(payload)
        current, units = forecast.current, forecast.current_units
        temperature_c = _convert(
            current.temperature_2m, units.temperature_2m, TEMPERATURE_TO_CELSIUS
        )
        wind_speed_mps = _convert(current.wind_speed_10m, units.wind_speed_10m, WIND_SPEED_TO_MPS)

        issues = find_issues(
            temperature_c=temperature_c,
            humidity_percent=current.relative_humidity_2m,
            wind_speed_mps=wind_speed_mps,
            observed_at=current.time,
            requested=city,
            answered_for=City(city.name, forecast.latitude, forecast.longitude),
            now=self._clock(),
        )
        return WeatherReading(
            city=city,
            observed_at=current.time,
            temperature_c=temperature_c,
            humidity_percent=current.relative_humidity_2m,
            wind_speed_mps=wind_speed_mps,
            issues=tuple(issues),
        )


class OpenMeteoGeocoder:
    """Adapts Open-Meteo's geocoding API to the `Geocoder` port."""

    def __init__(self, http_client: HttpClient) -> None:
        self._http_client = http_client

    def search(self, name: str, limit: int) -> list[City]:
        response = self._http_client.get_json(GEOCODING_URL, params={"name": name, "count": limit})
        try:
            matches = GeocodingPayload.model_validate(response).results
        except ValidationError as error:
            raise InvalidResponseError(
                f"Unexpected response from Open-Meteo geocoding: {_describe(error)}"
            ) from error
        return [
            City(match.name, match.latitude, match.longitude, match.country_code)
            for match in matches
        ]


def _convert(value: float, unit: str, converters: dict[str, Callable[[float], float]]) -> float:
    try:
        return converters[unit](value)
    except KeyError:
        raise InvalidResponseError(f"Open-Meteo used an unknown unit: {unit}") from None


def _describe(error: ValidationError) -> str:
    """`current.temperature_2m: Input should be less than or equal to 60`, for each failed field."""
    return "; ".join(
        f"{'.'.join(str(part) for part in issue['loc'])}: {issue['msg']}"
        for issue in error.errors()
    )
