"""The Open-Meteo connector: its URLs and parameters, its response contract, its units.

HTTP itself (timeouts, retries, rate limits, logs) comes from the connector SDK.
"""

from collections.abc import Callable, Sequence
from types import TracebackType
from typing import Any, Self

import requests
from connector_sdk import CallBudget, HttpClient, InvalidResponseError, Quota, RetryPolicy
from connector_sdk.http import DEFAULT_CONNECT_TIMEOUT_SECONDS
from pydantic import ValidationError

from open_meteo.models import Coordinates, CurrentConditions, Place
from open_meteo.payloads import CurrentUnits, ForecastPayload, GeocodingPayload

# The free API: "You may only use the free API services for non-commercial purposes"
# (open-meteo.com/en/terms).
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
# The commercial API: "The customer endpoint is customer-api.open-meteo.com; requests include
# &apikey=abc123", and "All parameters and response formats are otherwise identical to the free
# API" (open-meteo.com/en/pricing). Geocoding the same way: its `apikey` is "Only required to
# commercial use [...] The server URL requires the prefix customer-" (open-meteo.com/en/docs/
# geocoding-api).
CUSTOMER_FORECAST_URL = "https://customer-api.open-meteo.com/v1/forecast"
CUSTOMER_GEOCODING_URL = "https://customer-geocoding-api.open-meteo.com/v1/search"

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

# open-meteo.com/en/docs/geocoding-api: "Empty and single-character searches return no results";
# "Up to 100 results can be retrieved".
MIN_NAME_CHARS = 2
MAX_RESULTS = 100

# Populated places: GeoNames feature class P (geonames.org/export/codes.html), without the ones
# nobody lives in any more (PPLH historical, PPLQ abandoned, PPLW destroyed). Parks (PRK), dams
# (DAM), airports (AIRP) and the like are other classes.
POPULATED_PLACE_CODES = frozenset(
    {"PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLA5", "PPLC", "PPLCD", "PPLCH", "PPLF", "PPLG",
     "PPLL", "PPLR", "PPLS", "PPLX", "STLMT"}
)  # fmt: skip

# Open-Meteo's free API processes one request per client at a time and queues the rest; "More than
# 5 concurrent HTTP requests per client results in HTTP 429" (github.com/open-meteo/open-meteo,
# docs/api-rate-limiting.md, aeab72e).
MAX_CONCURRENT_REQUESTS = 5
# That doc again: on a 429 without Retry-After (a concurrency rejection) or a 503, "retry with
# increasing delays and a small random delay"; a spent quota comes with `Retry-After`.
RETRY_JITTER_SECONDS = 0.25


def error_reason(response: requests.Response) -> str | None:
    """Open-Meteo's own explanation of a failure: `{"error": true, "reason": "..."}`
    (open-meteo.com/en/docs, Errors). None when the body is not that."""
    try:
        body = response.json()
    except requests.JSONDecodeError:
        return None
    if isinstance(body, dict) and body.get("error") is True:
        reason = body.get("reason")
        return reason if isinstance(reason, str) else None
    return None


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


def create_http_client(  # noqa: PLR0913 - each option is its own concern
    timeout_seconds: float,
    max_retries: int,
    user_agent: str = "connector-open-meteo/1.0",
    *,
    connect_timeout_seconds: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    quotas: Sequence[Quota] = FREE_TIER_QUOTAS,
    max_requests_per_second: float = MAX_REQUESTS_PER_SECOND,
) -> HttpClient:
    """An SDK client tuned to Open-Meteo: calls spaced out, weighed against `quotas`, at most 5 in
    flight, retried with jitter, its errors carrying Open-Meteo's `reason`. The count is this
    client's own: share the client to share the count.

    `timeout_seconds` is the wait for an answer once connected; `connect_timeout_seconds` the wait
    for the connection. `quotas` default to the free tier's. A commercial plan has a monthly
    allowance instead ("Standard: 1M calls/month", /en/pricing): pass it, e.g.
    `(Quota(1_000_000, 31 * 24 * 60 * 60, "per month"),)`, or `()` to count nothing.
    """
    return HttpClient(
        timeout_seconds=timeout_seconds,
        connect_timeout_seconds=connect_timeout_seconds,
        retry=RetryPolicy(max_retries=max_retries, jitter_seconds=RETRY_JITTER_SECONDS),
        max_requests_per_second=max_requests_per_second,
        call_budget=CallBudget(quotas) if quotas else None,
        user_agent=user_agent,
        pool_maxsize=MAX_CONCURRENT_REQUESTS,
        max_concurrent_requests=MAX_CONCURRENT_REQUESTS,
        error_reason=error_reason,
    )


class OpenMeteoClient:
    def __init__(
        self,
        http_client: HttpClient,
        *,
        api_key: str | None = None,
        forecast_url: str | None = None,
        geocoding_url: str | None = None,
        geocoding_api_key: str | None = None,
    ) -> None:
        """The free API by default, for non-commercial use only.

        With `api_key`, both services go to their commercial hosts (`CUSTOMER_FORECAST_URL`,
        `CUSTOMER_GEOCODING_URL`) with the key as `apikey`; `forecast_url`, `geocoding_url` and
        `geocoding_api_key` override each part (a self-hosted server, another key). A key reaches
        only the request: logs mask it (`apikey` is a secret parameter) and error messages never
        carry the query.
        """
        geocoding_key = geocoding_api_key or api_key
        self._http_client = http_client
        self._forecast_url = forecast_url or (CUSTOMER_FORECAST_URL if api_key else FORECAST_URL)
        self._forecast_key = {"apikey": api_key} if api_key else {}
        self._geocoding_url = geocoding_url or (
            CUSTOMER_GEOCODING_URL if geocoding_key else GEOCODING_URL
        )
        self._geocoding_key = {"apikey": geocoding_key} if geocoding_key else {}

    def close(self) -> None:
        """Close the HTTP client's connections."""
        self._http_client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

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
            self._forecast_url,
            weight=forecast_weight(len(points), len(CurrentUnits.model_fields)),
            params={
                "latitude": ",".join(str(point.latitude) for point in points),
                "longitude": ",".join(str(point.longitude) for point in points),
                "current": ",".join(CurrentUnits.model_fields),
                "wind_speed_unit": "ms",  # The default is km/h.
                "timeformat": "unixtime",  # Unambiguous UTC instants, not naive local times.
                **self._forecast_key,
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
            for point, payload in zip(points, _by_location(payloads), strict=True)
        ]

    def search_places(
        self,
        name: str,
        limit: int,
        country_code: str | None = None,
        *,
        qualifier: str | None = None,
        populated_only: bool = True,
    ) -> list[Place]:
        """Up to `limit` places matching `name`, in Open-Meteo's order (its docs do not define it).

        - `qualifier`, a country or a first-level administrative area ("Vermont", "VT" for a US
          state, "Texas"), goes after a comma in `name`, as Open-Meteo asks; it must match exactly.
        - `country_code` (ISO 3166-1 alpha-2) keeps one country; it combines with `qualifier`.
        - Both filters apply before Open-Meteo's result limit (/en/docs/geocoding-api).
        - `populated_only` (the default) keeps cities, towns and villages: parks, dams and airports
          share names with them. To find `limit` of those among the rest, it asks for 100.
        - A name shorter than 2 characters matches nothing, per the docs: no request is made.
        """
        if not 1 <= limit <= MAX_RESULTS:
            raise ValueError(f"limit must be between 1 and {MAX_RESULTS}")
        name = name.strip()
        qualifier = qualifier.strip() if qualifier else None
        if qualifier and "," in qualifier:
            raise ValueError("qualifier is one country or area: it cannot contain a comma")
        if len(name) < MIN_NAME_CHARS:
            return []
        params: dict[str, str | int] = {
            "name": f"{name}, {qualifier}" if qualifier else name,
            "count": MAX_RESULTS if populated_only else limit,
        }
        if country_code:
            params["countryCode"] = country_code
        response = self._http_client.get_json(
            self._geocoding_url, params={**params, **self._geocoding_key}, weight=GEOCODING_WEIGHT
        )
        try:
            matches = GeocodingPayload.model_validate(response).results
        except ValidationError as error:
            raise InvalidResponseError(
                f"Unexpected response from Open-Meteo geocoding: {_describe(error)}"
            ) from error
        places = [
            Place(
                geonames_id=match.id,
                name=match.name,
                coordinates=Coordinates(match.latitude, match.longitude),
                country_code=match.country_code,
                country=match.country,
                region=match.admin1,
                feature_code=match.feature_code,
            )
            for match in matches
            if not populated_only or match.feature_code in POPULATED_PLACE_CODES
        ]
        return places[:limit]


def _by_location(payloads: list[Any]) -> list[Any]:
    """The answers in the order the places were asked, by each one's `location_id`.

    Open-Meteo numbers the places of a request from 0, in the order given, and leaves
    `location_id` out of the first answer (its `JsonWriter.swift` writes it only when not 0;
    `ForecastapiQuery.swift` defaults it to the place's index: github.com/open-meteo/open-meteo,
    f374d13). Answers that are not exactly 0..n-1 cannot be matched to places: none is used.
    """
    by_id = {_location_id(payload): payload for payload in payloads}
    asked = range(len(payloads))
    if len(by_id) != len(payloads) or set(by_id) != set(asked):
        raise InvalidResponseError(
            "Open-Meteo's answers do not match the places asked one to one (location_id)"
        )
    return [by_id[index] for index in asked]


def _location_id(payload: Any) -> int | None:
    if not isinstance(payload, dict):
        return None
    value = payload.get("location_id", 0)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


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
