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

# The free tier's limits (open-meteo.com/en/terms): 600 calls a minute, 5,000 an hour, 10,000 a
# day. One HTTP request is one call (pricing FAQ), whatever the number of coordinates in it as far
# as the docs say; geocoding is counted too, since nothing exempts it. Calls are spaced at 5 a
# second, within the minute's limit, and refused on this side once an hour's or a day's is spent:
# Open-Meteo reserves the right to block clients that misuse it.
MAX_REQUESTS_PER_SECOND = 5
FREE_TIER_QUOTAS = (
    Quota(600, 60, "per minute"),
    Quota(5_000, 60 * 60, "per hour"),
    Quota(10_000, 24 * 60 * 60, "per day"),
)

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
    """An SDK client tuned to Open-Meteo's free tier: calls spaced out, and counted against its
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

        A point whose answer is unusable gets an `InvalidResponseError` in its place, so one bad
        answer never discards the others. Raises when the whole response is unusable.
        """
        if not points:
            return []
        response = self._http_client.get_json(
            FORECAST_URL,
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
        response = self._http_client.get_json(GEOCODING_URL, params=params)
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
            observed_at=current.time,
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
