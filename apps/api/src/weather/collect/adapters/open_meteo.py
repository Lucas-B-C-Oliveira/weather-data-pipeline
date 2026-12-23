"""Adapters from the Open-Meteo connector to this project's ports.

The connector knows Open-Meteo; these classes know our models. They turn its answers into
`WeatherReading`s and `City`s, flag doubtful values (`quality.py`) and report unusable answers as
failures of the run.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from connector_sdk import InvalidResponseError
from open_meteo import Coordinates, CurrentConditions, OpenMeteoClient, create_http_client

from weather.collect.cities import geonames_id
from weather.collect.quality import find_issues
from weather.models import City, CityFailure, Collection, WeatherReading

USER_AGENT = "weather-api/1.0"


def open_meteo_client(timeout_seconds: float, max_retries: int) -> OpenMeteoClient:
    return OpenMeteoClient(create_http_client(timeout_seconds, max_retries, USER_AGENT))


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
