"""Adapters from the Open-Meteo connector to this project's ports.

The connector knows Open-Meteo; these classes know our models. They turn its answers into
`WeatherReading`s and `City`s, flag doubtful values (`quality.py`) and report unusable answers as
failures of the run.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from connector_sdk import InvalidResponseError, Quota
from open_meteo import (
    FREE_TIER_QUOTAS,
    Coordinates,
    CurrentConditions,
    OpenMeteoClient,
    create_http_client,
)

from weather.collect.cities import geonames_id
from weather.collect.quality import find_issues
from weather.config import Settings
from weather.models import City, CityFailure, Collection, WeatherReading

USER_AGENT = "weather-api/1.0"
MONTH_SECONDS = 31 * 24 * 60 * 60


def open_meteo_client(settings: Settings) -> OpenMeteoClient:
    """The connector as the settings say: the free API and its limits; or, with a commercial
    plan's key, the customer hosts and the plan's monthly allowance (`create_http_client` takes
    the quotas a plan passes)."""
    key = settings.open_meteo_api_key.get_secret_value() if settings.open_meteo_api_key else None
    quotas = (
        (Quota(settings.open_meteo_calls_per_month, MONTH_SECONDS, "per month"),)
        if key
        else FREE_TIER_QUOTAS
    )
    http = create_http_client(
        settings.request_timeout_seconds, settings.max_retries, USER_AGENT, quotas=quotas
    )
    forecast = settings.open_meteo_forecast_url
    geocoding = settings.open_meteo_geocoding_url
    # With a key, the connector picks both customer hosts itself; a URL set here overrides it.
    return OpenMeteoClient(
        http,
        api_key=key,
        forecast_url=str(forecast) if forecast else None,
        geocoding_url=str(geocoding) if geocoding else None,
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


class OpenMeteoWeatherProvider:
    """The `WeatherProvider` port, over Open-Meteo's current conditions."""

    def __init__(self, client: OpenMeteoClient, clock: Callable[[], datetime] = _utc_now) -> None:
        self._client = client
        self._clock = clock

    def fetch_current(self, cities: Sequence[City]) -> Collection:
        answers = self._client.current_conditions(
            [Coordinates(city.latitude, city.longitude) for city in cities]
        )
        readings: list[WeatherReading] = []
        failures: list[CityFailure] = []
        for city, answer in zip(cities, answers, strict=True):
            if isinstance(answer, InvalidResponseError):
                failures.append(CityFailure(city.label, str(answer)))
            else:
                readings.append(self._to_reading(city, answer))
        return Collection(readings, failures)

    def _to_reading(self, city: City, conditions: CurrentConditions) -> WeatherReading:
        issues = find_issues(
            temperature_c=conditions.temperature_c,
            humidity_percent=conditions.relative_humidity_percent,
            wind_speed_mps=conditions.wind_speed_mps,
            observed_at=conditions.observed_at,
            requested=city,
            answered_for=City(
                city.id, city.name, conditions.answered.latitude, conditions.answered.longitude
            ),
            now=self._clock(),
        )
        return WeatherReading(
            city=city,
            observed_at=conditions.observed_at,
            temperature_c=conditions.temperature_c,
            humidity_percent=conditions.relative_humidity_percent,
            wind_speed_mps=conditions.wind_speed_mps,
            issues=tuple(issues),
        )


class OpenMeteoGeocoder:
    """The `Geocoder` port, over Open-Meteo's geocoding."""

    def __init__(self, client: OpenMeteoClient) -> None:
        self._client = client

    def search(
        self,
        name: str,
        limit: int,
        country_code: str | None = None,
        *,
        qualifier: str | None = None,
    ) -> list[City]:
        """Populated places only: the connector leaves out parks, dams and airports."""
        return [
            City(
                id=geonames_id(place.geonames_id),
                name=place.name,
                latitude=place.coordinates.latitude,
                longitude=place.coordinates.longitude,
                country_code=place.country_code,
                country=place.country,
                region=place.region,
            )
            for place in self._client.search_places(name, limit, country_code, qualifier=qualifier)
        ]
