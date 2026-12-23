"""The Open-Meteo connector: its URLs and parameters, its response contract, its units.

HTTP itself (timeouts, retries, rate limits, logs) comes from the connector SDK.
"""

from collections.abc import Callable, Sequence
from typing import Any

from connector_sdk import CallBudget, HttpClient, InvalidResponseError, Quota, RetryPolicy
from pydantic import ValidationError

from open_meteo.models import Coordinates, CurrentConditions, Place
from open_meteo.payloads import CurrentUnits, ForecastPayload, GeocodingPayload

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

# The free tier's limits. Terms (open-meteo.com/en/terms): "Less than 10'000 API calls per day,
# 5'000 per hour and 600 per minute"; pricing (open-meteo.com/en/pricing): 300.000 a month. "Less
# than" N is at most N - 1, whatever the calls weigh. No calendar month is longer than 31 days, so
# 300,000 in any 31 days keeps every month within it. Calls are also spaced at 5 a second; a call
# that does not fit is refused on this side: Open-Meteo reserves the right to block clients that
# misuse it.
MAX_REQUESTS_PER_SECOND = 5
FREE_TIER_QUOTAS = (
    Quota(599, 60, "per minute"),
    Quota(4_999, 60 * 60, "per hour"),
    Quota(9_999, 24 * 60 * 60, "per day"),
    Quota(300_000, 31 * 24 * 60 * 60, "per month"),
)

# Open-Meteo weighs a forecast request: "The number of locations is now a factor"
# (openmeteo.substack.com/p/weather-data-for-multiple-locations), and "fractional counts are used"
# (open-meteo.com/en/pricing). Its server counts each location as max(1, variables / 10,
# variables / 10 * days / 14) and adds them up: `calculateQueryWeight` in
# github.com/open-meteo/open-meteo, Sources/App/Helper/Writer/ForecastApiResult.swift (3e59b74).
# Its free API reports the result in `X-RateLimit-Cost`: 2.0 for two places, three variables.
REFERENCE_VARIABLES = 10
REFERENCE_DAYS = 14
# Without `forecast_days`, the API covers 7 days (open-meteo.com/en/docs).
DEFAULT_FORECAST_DAYS = 7

# Geocoding is another service: its answers carry no `X-RateLimit-*` headers and its docs state no
# weight. Nothing exempts it from the terms either, so each search counts as one call.
GEOCODING_WEIGHT = 1.0


def forecast_weight(locations: int, variables: int, days: float = DEFAULT_FORECAST_DAYS) -> float:
    """What Open-Meteo counts one forecast request as, in calls."""
    variables_fraction = variables / REFERENCE_VARIABLES
    per_location = max(1.0, variables_fraction, variables_fraction * days / REFERENCE_DAYS)
    return locations * per_location


# Units are requested as °C and m/s. Another unit Open-Meteo knows is converted; an unknown unit
# makes the answer unusable.
TEMPERATURE_TO_CELSIUS: dict[str, Callable[[float], float]] = {
    "°C": lambda value: value,
    "°F": lambda value: (value - 32) * 5 / 9,
}
WIND_SPEED_TO_MPS: dict[str, Callable[[float], float]] = {
    "m/s": lambda value: value,
    "km/h": lambda value: value / 3.6,
    "mp/h": lambda value: value * 0.44704,
    "mph": lambda value: value * 0.44704,
    "kn": lambda value: value * 0.514444,
}


def create_http_client(
    timeout_seconds: float, max_retries: int, user_agent: str = "connector-open-meteo/1.0"
) -> HttpClient:
    """An SDK client tuned to Open-Meteo's free tier: calls spaced out, and weighed against its
    quotas. The count is this client's own: share the client to share the count."""
    return HttpClient(
        timeout_seconds=timeout_seconds,
        retry=RetryPolicy(max_retries=max_retries),
        max_requests_per_second=MAX_REQUESTS_PER_SECOND,
        call_budget=CallBudget(FREE_TIER_QUOTAS),
        user_agent=user_agent,
    )


class OpenMeteoClient:
    def __init__(self, http_client: HttpClient) -> None:
        self._http_client = http_client

    def current_conditions(
        self, points: Sequence[Coordinates]
    ) -> list[CurrentConditions | InvalidResponseError]:
        """The current weather at every point, in the same order, fetched in one request.

        That request weighs one call per point (`forecast_weight`), charged to the client's quotas.
        A point whose answer is unusable gets an `InvalidResponseError` in its place, so one bad
        answer never discards the others. Raises when the whole response is unusable.
        """
        if not points:
            return []
        response = self._http_client.get_json(
            FORECAST_URL,
            weight=forecast_weight(len(points), len(CurrentUnits.model_fields)),
            params={
                "latitude": ",".join(str(point.latitude) for point in points),
                "longitude": ",".join(str(point.longitude) for point in points),
                "current": ",".join(CurrentUnits.model_fields),
                "wind_speed_unit": "ms",  # The default is km/h.
                "timeformat": "unixtime",  # Unambiguous UTC instants, not naive local times.
            },
        )
        # One location gets a bare object; several get a list.
        payloads = response if isinstance(response, list) else [response]
        if len(payloads) != len(points):
            raise InvalidResponseError(
                f"Asked Open-Meteo for {len(points)} places, got {len(payloads)}"
            )
        return [
            _parse_conditions(point, payload)
            for point, payload in zip(points, payloads, strict=True)
        ]

    def search_places(self, name: str, limit: int, country_code: str | None = None) -> list[Place]:
        """Places matching the name, best match first, only in one country when it is given."""
        params: dict[str, str | int] = {"name": name, "count": limit}
        if country_code:
            params["countryCode"] = country_code
        response = self._http_client.get_json(GEOCODING_URL, params=params, weight=GEOCODING_WEIGHT)
        try:
            matches = GeocodingPayload.model_validate(response).results
        except ValidationError as error:
            raise InvalidResponseError(
                f"Unexpected response from Open-Meteo geocoding: {_describe(error)}"
            ) from error
        return [
            Place(
                geonames_id=match.id,
                name=match.name,
                coordinates=Coordinates(match.latitude, match.longitude),
                country_code=match.country_code,
                country=match.country,
                region=match.admin1,
            )
            for match in matches
        ]


def _parse_conditions(
    requested: Coordinates, payload: Any
) -> CurrentConditions | InvalidResponseError:
    try:
        forecast = ForecastPayload.model_validate(payload)
        units, current = forecast.current_units, forecast.current
        return CurrentConditions(
            requested=requested,
            answered=Coordinates(forecast.latitude, forecast.longitude),
            observed_at=current.valid_at,
            temperature_c=_convert(
                current.temperature_2m, units.temperature_2m, TEMPERATURE_TO_CELSIUS
            ),
            relative_humidity_percent=current.relative_humidity_2m,
            wind_speed_mps=_convert(
                current.wind_speed_10m, units.wind_speed_10m, WIND_SPEED_TO_MPS
            ),
        )
    except ValidationError as error:
        return InvalidResponseError(f"Invalid response from Open-Meteo: {_describe(error)}")
    except InvalidResponseError as error:
        return error


def _convert(value: float, unit: str, converters: dict[str, Callable[[float], float]]) -> float:
    try:
        return converters[unit](value)
    except KeyError:
        raise InvalidResponseError(f"Open-Meteo used an unknown unit: {unit}") from None


def _describe(error: ValidationError) -> str:
    """`current.temperature_2m: Input should be a valid number`, for each failed field."""
    return "; ".join(
        f"{'.'.join(str(part) for part in issue['loc'])}: {issue['msg']}"
        for issue in error.errors()
    )
