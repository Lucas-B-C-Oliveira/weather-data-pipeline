"""Adapters from the Open-Meteo connector to this project's ports.

The connector knows Open-Meteo; these classes know our models. They turn its answers into
`WeatherReading`s and `City`s, flag doubtful values (`quality.py`) and report unusable answers as
failures of the run.
"""

import math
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
from open_meteo.client import MAX_CONCURRENT_REQUESTS

from weather.collect.cities import geonames_id, has_unstorable_characters, storable
from weather.collect.quality import find_issues
from weather.config import Settings
from weather.models import City, CityFailure, Collection, WeatherReading
from weather.process.report import celsius_to_fahrenheit, mps_to_mph

USER_AGENT = "weather-api/1.0"


def open_meteo_client(settings: Settings) -> OpenMeteoClient:
    """The connector as the settings say: the free API and its limits; or, with a commercial
    plan's key, the customer hosts and the plan's concurrency.

    With a key, nothing is counted here. A plan's allowance "resets every month on the day of the
    month associated with your subscription start date", and a key over it is answered "403
    Forbidden [...] Your API key is over quota." (github.com/open-meteo/open-meteo, docs/
    api-rate-limiting.md), which the connector reports as a spent quota (a `503` on
    `/v1/locations`, a failure of each city in a collection). A local count could not follow
    that date across restarts, so it would refuse calls Open-Meteo allows, or allow ones it
    refuses. Its pricing page says today that "Until it is available, monthly limits are not
    enforced" (open-meteo.com/en/pricing, about a usage portal still in development): the 403 is
    handled for when they are. The calls are still spaced out and limited to the plan's
    concurrency.
    """
    key = settings.open_meteo_api_key.get_secret_value() if settings.open_meteo_api_key else None
    quotas: tuple[Quota, ...] = () if key else FREE_TIER_QUOTAS
    http = create_http_client(
        settings.request_timeout_seconds,
        settings.max_retries,
        USER_AGENT,
        connect_timeout_seconds=settings.connect_timeout_seconds,
        deadline_seconds=settings.open_meteo_deadline_seconds,
        quotas=quotas,
        # The free API processes one request at a time; a plan says how many (`MAX_CONCURRENT_
        # REQUESTS` in the connector).
        max_concurrent_requests=(
            settings.open_meteo_max_concurrent_requests if key else MAX_CONCURRENT_REQUESTS
        ),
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


# Past this magnitude a value is not a doubtful measurement but a corrupted number: the plausible
# extremes are 60 °C, 100 % and 120 m/s (`collect/quality.py`), four orders of magnitude below.
# A doubtful value (150 % humidity, 70 °C) is kept and flagged; one of a million is unusable, and
# near the largest float it breaks the conversions and the charts' scale.
MAX_MAGNITUDE = 1e6


def _usable(conditions: CurrentConditions) -> bool:
    """Whether every value is a number of possible magnitude (`MAX_MAGNITUDE`), and every
    conversion the API serves (°F, mph) a finite number."""
    values = (
        conditions.temperature_c,
        conditions.relative_humidity_percent,
        conditions.wind_speed_mps,
    )
    conversions = (
        celsius_to_fahrenheit(conditions.temperature_c),
        mps_to_mph(conditions.wind_speed_mps),
    )
    return all(math.isfinite(v) and abs(v) <= MAX_MAGNITUDE for v in values) and all(
        math.isfinite(v) for v in conversions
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
                failures.append(CityFailure(city.label, storable(str(answer))))
            elif not _usable(answer):
                # Unusable: the database refuses a non-number, and a value of impossible size is a
                # corrupted number, not a doubtful one (`MAX_MAGNITUDE`).
                failures.append(
                    CityFailure(city.label, "Open-Meteo sent a value that is not a usable number")
                )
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
        """Populated places only: the connector leaves out parks, dams and airports. A place whose
        name, region or country holds a control character or a lone surrogate is left out too: it
        could not be stored
        (PostgreSQL refuses NUL), and would fail the whole run's save."""
        places = self._client.search_places(name, limit, country_code, qualifier=qualifier)
        return [
            City(
                id=geonames_id(place.geonames_id),
                name=place.name,
                latitude=place.coordinates.latitude,
                longitude=place.coordinates.longitude,
                country_code=place.country_code,
                country=place.country,
                region=place.region,
                population=place.population,
            )
            for place in places
            if not any(
                has_unstorable_characters(text)
                for text in (place.name, place.region, place.country, place.country_code)
            )
        ]
