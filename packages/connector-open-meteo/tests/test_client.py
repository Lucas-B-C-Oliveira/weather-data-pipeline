import logging
from datetime import UTC, datetime
from typing import Any

import pytest
import requests
import responses
from connector_sdk import (
    CallBudget,
    HttpClient,
    InvalidResponseError,
    Quota,
    QuotaExhaustedError,
    RetryPolicy,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)

from open_meteo import (
    CUSTOMER_FORECAST_URL,
    CUSTOMER_GEOCODING_URL,
    FORECAST_URL,
    FREE_TIER_QUOTAS,
    GEOCODING_URL,
    Coordinates,
    CurrentConditions,
    OpenMeteoClient,
    Place,
    create_http_client,
    error_reason,
    forecast_weight,
)

TOKYO = Coordinates(35.6895, 139.6917)
LONDON = Coordinates(51.5074, -0.1278)
OBSERVED_AT = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


@pytest.fixture
def client() -> OpenMeteoClient:
    return OpenMeteoClient(HttpClient(timeout_seconds=1, retry=RetryPolicy(max_retries=0)))


def answer(
    at: Coordinates = TOKYO,
    *,
    temperature_unit: str = "°C",
    wind_unit: str = "m/s",
    **current: Any,
) -> dict[str, Any]:
    """An Open-Meteo answer, as a real one, unless told otherwise."""
    return {
        "latitude": at.latitude + 0.02,
        "longitude": at.longitude - 0.03,
        "current_units": {
            "temperature_2m": temperature_unit,
            "relative_humidity_2m": "%",
            "wind_speed_10m": wind_unit,
        },
        "current": {
            "time": int(OBSERVED_AT.timestamp()),
            "interval": 900,
            "temperature_2m": 15.0,
            "relative_humidity_2m": 60,
            "wind_speed_10m": 3.0,
            **current,
        },
    }


def numbered(*payloads: dict[str, Any]) -> list[dict[str, Any]]:
    """Several answers as Open-Meteo sends them: `location_id` on all but the first (0)."""
    return [
        payload if i == 0 else {**payload, "location_id": i} for i, payload in enumerate(payloads)
    ]


@responses.activate
def test_fetches_every_point_in_one_request(client):
    responses.get(FORECAST_URL, json=numbered(answer(TOKYO), answer(LONDON, temperature_2m=12.0)))

    conditions = client.current_conditions([TOKYO, LONDON])

    assert [c.temperature_c for c in conditions] == [15.0, 12.0]
    assert len(responses.calls) == 1
    params = responses.calls[0].request.params
    assert params["latitude"] == "35.6895,51.5074"
    assert (params["wind_speed_unit"], params["timeformat"]) == ("ms", "unixtime")


@responses.activate
def test_returns_validated_conditions_in_metric_units(client):
    responses.get(FORECAST_URL, json=answer())

    assert client.current_conditions([TOKYO]) == [
        CurrentConditions(
            requested=TOKYO,
            answered=Coordinates(TOKYO.latitude + 0.02, TOKYO.longitude - 0.03),
            observed_at=OBSERVED_AT,
            temperature_c=15.0,
            relative_humidity_percent=60,
            wind_speed_mps=3.0,
        )
    ]


@pytest.mark.parametrize(
    ("units", "values", "expected"),
    [
        pytest.param(("°F", "km/h"), (59.0, 18.0), (15.0, 5.0), id="°F and km/h"),
        pytest.param(("°C", "kn"), (15.0, 10.0), (15.0, 5.14), id="knots"),
    ],
)
@responses.activate
def test_converts_other_known_units(client, units, values, expected):
    payload = answer(temperature_unit=units[0], wind_unit=units[1])
    payload["current"].update(temperature_2m=values[0], wind_speed_10m=values[1])
    responses.get(FORECAST_URL, json=payload)

    (conditions,) = client.current_conditions([TOKYO])

    assert (round(conditions.temperature_c, 2), round(conditions.wind_speed_mps, 2)) == expected


@pytest.mark.parametrize(
    ("unusable", "reason"),
    [
        pytest.param(answer(temperature_2m=None), "current.temperature_2m", id="value missing"),
        pytest.param(answer(temperature_2m="hot"), "valid number", id="wrong type"),
        pytest.param(answer(wind_unit="furlongs/fortnight"), "unknown unit", id="unknown unit"),
        pytest.param({}, "Invalid response", id="schema changed"),
    ],
)
@responses.activate
def test_an_unusable_answer_takes_its_place_without_discarding_the_others(client, unusable, reason):
    responses.get(FORECAST_URL, json=numbered(unusable, answer(LONDON)))

    bad, good = client.current_conditions([TOKYO, LONDON])

    assert isinstance(bad, InvalidResponseError)
    assert reason in str(bad)
    assert isinstance(good, CurrentConditions)


@responses.activate
def test_does_not_judge_whether_values_are_plausible(client):
    responses.get(FORECAST_URL, json=answer(relative_humidity_2m=140))

    (conditions,) = client.current_conditions([TOKYO])

    assert conditions.relative_humidity_percent == 140


@responses.activate
def test_rejects_a_truncated_response(client):
    responses.get(FORECAST_URL, json=[answer()])

    with pytest.raises(InvalidResponseError, match="Asked Open-Meteo for 2 places, got 1"):
        client.current_conditions([TOKYO, LONDON])


def test_asks_nothing_for_no_point(client):
    assert client.current_conditions([]) == []


SPRINGFIELD_IL = {
    "id": 4250542,
    "name": "Springfield",
    "latitude": 39.80172,
    "longitude": -89.64371,
    "country_code": "US",
    "country": "United States",
    "admin1": "Illinois",
    "feature_code": "PPLA",
}
# What the live API answers for "Springfield, Illinois" (2026-12-23), past the city itself.
SPRINGFIELD_PARK = {
    **SPRINGFIELD_IL,
    "id": 4912327,
    "name": "Springfield Park",
    "feature_code": "PRK",
}
LINCOLN_AIRPORT = {
    **SPRINGFIELD_IL,
    "id": 6299113,
    "name": "Abraham Lincoln Capital Airport",
    "feature_code": "AIRP",
}


@responses.activate
def test_finds_places_by_name_with_what_tells_namesakes_apart(client):
    responses.get(GEOCODING_URL, json={"results": [SPRINGFIELD_IL]})

    assert client.search_places("springfield", limit=1) == [
        Place(
            geonames_id=4250542,
            name="Springfield",
            coordinates=Coordinates(39.80172, -89.64371),
            country_code="US",
            country="United States",
            region="Illinois",
            feature_code="PPLA",
        )
    ]
    # Asks for Open-Meteo's maximum, to find a populated place among parks and airports.
    assert responses.calls[0].request.params == {"name": "springfield", "count": "100"}


@responses.activate
def test_searches_one_country_when_asked(client):
    responses.get(GEOCODING_URL, json={"results": [SPRINGFIELD_IL]})

    client.search_places("Springfield", limit=5, country_code="US")

    assert responses.calls[0].request.params["countryCode"] == "US"


@responses.activate
def test_finds_nothing_for_an_unknown_name(client):
    responses.get(GEOCODING_URL, json={"generationtime_ms": 0.1})

    assert client.search_places("Xanadu Prime", limit=1) == []


@responses.activate
def test_rejects_an_unexpected_geocoding_response(client):
    responses.get(GEOCODING_URL, json={"results": [{"name": "Lisbon"}]})

    with pytest.raises(InvalidResponseError, match="Unexpected response"):
        client.search_places("Lisbon", limit=1)


def test_stays_within_the_free_tier_terms():
    # "Less than 10'000 API calls per day, 5'000 per hour and 600 per minute"; 300.000 a month.
    assert [(q.calls, q.per_seconds) for q in FREE_TIER_QUOTAS] == [
        (599, 60),
        (4_999, 3_600),
        (9_999, 86_400),
        (300_000, 31 * 86_400),
    ]
    assert create_http_client(timeout_seconds=1, max_retries=0)._call_budget is not None


@pytest.mark.parametrize(
    ("locations", "variables", "days", "weight"),
    [
        pytest.param(2, 3, 7, 2.0, id="this connector's request: X-RateLimit-Cost 2.0"),
        pytest.param(1, 15, 14, 1.5, id="pricing FAQ: 2 weeks, 15 variables"),
        pytest.param(1, 15, 28, 3.0, id="pricing FAQ: 4 weeks, 15 variables"),
        pytest.param(10, 1, 3650, 260.71, id="blog: 10 places, 1 variable, 3650 days"),
        pytest.param(1, 1, 1, 1.0, id="never less than one per place"),
    ],
)
def test_weighs_a_forecast_request_as_open_meteo_does(locations, variables, days, weight):
    assert round(forecast_weight(locations, variables, days), 2) == weight


def budgeted_client() -> OpenMeteoClient:
    budget = CallBudget(FREE_TIER_QUOTAS, clock=lambda: 0.0)
    return OpenMeteoClient(
        HttpClient(timeout_seconds=1, retry=RetryPolicy(max_retries=0), call_budget=budget)
    )


@responses.activate
def test_a_request_for_many_places_spends_one_call_per_place():
    points = [Coordinates(float(i % 90), 0.0) for i in range(300)]
    responses.get(FORECAST_URL, json=numbered(*(answer(point) for point in points)))
    responses.get(FORECAST_URL, json=numbered(*(answer(point) for point in points[:299])))
    client = budgeted_client()

    client.current_conditions(points)  # 300 of the minute's 599
    client.current_conditions(points[:299])  # 599
    with pytest.raises(QuotaExhaustedError, match="Quota of 599 calls per minute spent"):
        client.current_conditions(points[:1])

    assert len(responses.calls) == 2


def test_a_request_heavier_than_a_minute_allows_is_never_sent():
    points = [Coordinates(0.0, 0.0)] * 600

    with pytest.raises(QuotaExhaustedError, match="weighing 600 exceeds the whole quota of 599"):
        budgeted_client().current_conditions(points)


@pytest.mark.parametrize(
    ("current", "reason"),
    [
        pytest.param({"temperature_2m": "12.5"}, "current.temperature_2m", id="number as text"),
        pytest.param({"relative_humidity_2m": True}, "current.relative_humidity_2m", id="bool"),
        pytest.param({"time": "2026-12-22T12:00"}, "current.time", id="time without a zone"),
        pytest.param({"time": "2026-12-22T12:00Z"}, "current.time", id="time as text"),
    ],
)
@responses.activate
def test_a_value_of_the_wrong_type_is_unusable_even_if_it_could_be_converted(
    client, current, reason
):
    responses.get(FORECAST_URL, json=answer(**current))

    (conditions,) = client.current_conditions([TOKYO])

    assert isinstance(conditions, InvalidResponseError)
    assert reason in str(conditions)


@responses.activate
def test_a_geocoding_id_as_text_is_unexpected(client):
    responses.get(GEOCODING_URL, json={"results": [{**SPRINGFIELD_IL, "id": "4250542"}]})

    with pytest.raises(InvalidResponseError, match=r"results\.0\.id"):
        client.search_places("Springfield", limit=1)


@responses.activate
def test_sends_the_qualifier_after_a_comma_in_the_name_with_the_country_code(client):
    responses.get(GEOCODING_URL, json={"results": [SPRINGFIELD_IL]})

    client.search_places(" Springfield ", limit=1, country_code="US", qualifier=" Vermont ")

    params = responses.calls[0].request.params
    assert (params["name"], params["countryCode"]) == ("Springfield, Vermont", "US")


@responses.activate
def test_offers_only_populated_places_by_default(client):
    responses.get(
        GEOCODING_URL, json={"results": [SPRINGFIELD_PARK, LINCOLN_AIRPORT, SPRINGFIELD_IL]}
    )

    places = client.search_places("Springfield", limit=5, qualifier="Illinois")

    assert [(p.name, p.feature_code) for p in places] == [("Springfield", "PPLA")]


@responses.activate
def test_keeps_every_kind_of_place_when_asked(client):
    responses.get(
        GEOCODING_URL, json={"results": [SPRINGFIELD_IL, SPRINGFIELD_PARK, LINCOLN_AIRPORT]}
    )

    places = client.search_places("Springfield", limit=2, populated_only=False)

    assert [p.feature_code for p in places] == ["PPLA", "PRK"]
    assert responses.calls[0].request.params["count"] == "2"


@pytest.mark.parametrize(
    ("code", "kept"),
    [("PPL", True), ("PPLC", True), ("PPLX", True), ("PPLH", False), ("PPLW", False),
     ("DAM", False), (None, False)],
)  # fmt: skip
@responses.activate
def test_populated_means_geonames_class_p_still_lived_in(client, code, kept):
    responses.get(GEOCODING_URL, json={"results": [{**SPRINGFIELD_IL, "feature_code": code}]})

    assert bool(client.search_places("Springfield", limit=1)) is kept


@responses.activate
def test_returns_at_most_the_limit_in_open_meteos_order(client):
    others = [{**SPRINGFIELD_IL, "id": 10 + i} for i in range(4)]
    responses.get(GEOCODING_URL, json={"results": others})

    assert [p.geonames_id for p in client.search_places("Springfield", limit=2)] == [10, 11]


@pytest.mark.parametrize("name", ["", " ", "L", " L "])
@responses.activate
def test_a_name_shorter_than_two_characters_matches_nothing_without_asking(client, name):
    assert client.search_places(name, limit=5) == []
    assert not responses.calls


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"limit": 0}, "between 1 and 100"),
        ({"limit": 101}, "between 1 and 100"),
        ({"limit": 1, "qualifier": "Springfield, IL"}, "cannot contain a comma"),
    ],
)
def test_refuses_what_open_meteo_cannot_answer(client, options, message):
    with pytest.raises(ValueError, match=message):
        client.search_places("Springfield", **options)


def test_error_reason_reads_open_meteos_error_object():
    def response(body: bytes) -> requests.Response:
        answer = requests.Response()
        answer.status_code = 400
        answer._content = body
        return answer

    assert error_reason(response(b'{"error":true,"reason":"Latitude must be in range"}')) == (
        "Latitude must be in range"
    )
    assert error_reason(response(b'{"reason":"no error flag"}')) is None
    assert error_reason(response(b'{"error":true,"reason":42}')) is None
    assert error_reason(response(b"<html>")) is None


@responses.activate
def test_a_rejection_carries_open_meteos_reason():
    # Only because the reason quotes nothing that was sent ("100" would be, with count=100).
    responses.get(
        GEOCODING_URL,
        status=400,
        json={"error": True, "reason": "Parameter count must be between 1 and 100."},
    )

    with pytest.raises(UpstreamRejectedError) as raised:
        OpenMeteoClient(create_http_client(1, 0)).search_places(
            "Lisbon", limit=5, populated_only=False
        )

    assert str(raised.value) == (
        "geocoding-api.open-meteo.com/v1/search answered 400 (Bad Request): "
        "Parameter count must be between 1 and 100."
    )


@responses.activate
def test_a_spent_quota_at_open_meteo_is_a_quota_error_with_its_wait_and_reason():
    # The free API's answer once a quota is spent (docs/api-rate-limiting.md).
    responses.get(
        FORECAST_URL,
        status=429,
        headers={"Retry-After": "42"},
        json={
            "error": True,
            "reason": "Minutely API request limit exceeded. Please try again in one minute.",
        },
    )

    with pytest.raises(QuotaExhaustedError) as raised:
        OpenMeteoClient(create_http_client(1, 3)).current_conditions([TOKYO])

    assert raised.value.retry_after_seconds == 42
    assert str(raised.value).endswith(
        ": Minutely API request limit exceeded. Please try again in one minute."
    )
    assert len(responses.calls) == 1  # 42 s is longer than the client waits


@responses.activate
def test_a_concurrency_rejection_is_retried_then_unavailable_not_a_spent_quota():
    responses.get(
        FORECAST_URL, status=429, json={"error": True, "reason": "Too many concurrent requests"}
    )
    http = create_http_client(1, 1)
    http._sleep = lambda _: None

    with pytest.raises(UpstreamUnavailableError) as raised:
        OpenMeteoClient(http).current_conditions([TOKYO])

    assert not isinstance(raised.value, QuotaExhaustedError)
    assert "Too many concurrent requests (after 1 retry)" in str(raised.value)
    assert len(responses.calls) == 2


def test_the_http_client_keeps_within_open_meteos_concurrency_limit():
    http = create_http_client(1, 0)

    assert http._in_flight is not None
    assert http._in_flight._value == 5
    assert http._session.get_adapter(FORECAST_URL)._pool_maxsize == 5


def test_closes_its_connections(monkeypatch):
    http = create_http_client(1, 0)
    closed: list[bool] = []
    monkeypatch.setattr(http, "close", lambda: closed.append(True))

    with OpenMeteoClient(http):
        pass

    assert closed == [True]


@responses.activate
def test_matches_each_answer_to_its_place_by_location_id(client):
    tokyo, london = numbered(answer(TOKYO, temperature_2m=15.0), answer(LONDON, temperature_2m=2.0))
    responses.get(FORECAST_URL, json=[london, tokyo])  # out of order

    conditions = client.current_conditions([TOKYO, LONDON])

    assert [(c.requested, c.temperature_c) for c in conditions] == [(TOKYO, 15.0), (LONDON, 2.0)]


@pytest.mark.parametrize(
    "location_ids",
    [
        pytest.param([None, None], id="both unnumbered: both claim place 0"),
        pytest.param([None, 2], id="a place that was not asked"),
        pytest.param([None, "1"], id="an id that is not a number"),
    ],
)
@responses.activate
def test_answers_that_do_not_map_one_to_one_are_all_unusable(client, location_ids):
    payloads = [answer(TOKYO), answer(LONDON)]
    for payload, location_id in zip(payloads, location_ids, strict=True):
        if location_id is not None:
            payload["location_id"] = location_id
    responses.get(FORECAST_URL, json=payloads)

    with pytest.raises(InvalidResponseError, match="do not match the places asked"):
        client.current_conditions([TOKYO, LONDON])


@responses.activate
def test_an_answer_that_is_not_an_object_cannot_be_matched(client):
    responses.get(FORECAST_URL, json=["oops", answer(LONDON) | {"location_id": 1}])

    with pytest.raises(InvalidResponseError, match="do not match the places asked"):
        client.current_conditions([TOKYO, LONDON])


@pytest.mark.parametrize("interval", [3600, None])
@responses.activate
def test_current_values_on_any_step_but_15_minutes_are_unusable(client, interval):
    payload = answer()
    if interval is None:
        del payload["current"]["interval"]
    else:
        payload["current"]["interval"] = interval
    responses.get(FORECAST_URL, json=payload)

    (conditions,) = client.current_conditions([TOKYO])

    assert isinstance(conditions, InvalidResponseError)
    assert "current.interval" in str(conditions)


@responses.activate
def test_an_api_key_goes_to_the_commercial_host_and_never_into_logs_or_errors(caplog):
    responses.get(
        CUSTOMER_FORECAST_URL,
        status=400,
        json={"error": True, "reason": "Invalid API key k3y-s3cr3t"},
    )
    client = OpenMeteoClient(create_http_client(1, 0), api_key="k3y-s3cr3t")

    with caplog.at_level(logging.INFO), pytest.raises(UpstreamRejectedError) as raised:
        client.current_conditions([TOKYO])

    assert responses.calls[0].request.params["apikey"] == "k3y-s3cr3t"
    assert "apikey=***" in caplog.text
    assert "k3y-s3cr3t" not in caplog.text
    assert "k3y-s3cr3t" not in str(raised.value)
    assert str(raised.value) == "customer-api.open-meteo.com/v1/forecast answered 400 (Bad Request)"


@responses.activate
def test_a_key_sends_geocoding_to_its_customer_host_too_unless_told_otherwise():
    responses.get(CUSTOMER_GEOCODING_URL, json={"results": [SPRINGFIELD_IL]})
    responses.get("https://geo.example.com/v1/search", json={"results": [SPRINGFIELD_IL]})
    http = create_http_client(1, 0)

    OpenMeteoClient(http, api_key="k").search_places("Springfield", limit=1)
    OpenMeteoClient(
        http, api_key="k", geocoding_url="https://geo.example.com/v1/search", geocoding_api_key="g"
    ).search_places("Springfield", limit=1)

    first, second = (call.request for call in responses.calls)
    assert first.url.startswith(CUSTOMER_GEOCODING_URL)
    assert first.params["apikey"] == "k"
    assert second.params["apikey"] == "g"


@responses.activate
def test_without_a_key_geocoding_uses_the_free_host_and_sends_no_key():
    responses.get(GEOCODING_URL, json={"results": [SPRINGFIELD_IL]})

    OpenMeteoClient(create_http_client(1, 0)).search_places("Springfield", limit=1)

    assert "apikey" not in responses.calls[0].request.params


@responses.activate
def test_the_forecast_host_can_be_any_url():
    responses.get("https://weather.example.com/v1/forecast", json=answer())

    OpenMeteoClient(
        create_http_client(1, 0), forecast_url="https://weather.example.com/v1/forecast"
    ).current_conditions([TOKYO])

    assert len(responses.calls) == 1


def test_quotas_are_the_free_tiers_unless_the_caller_passes_its_plans():
    monthly = (Quota(1_000_000, 31 * 86_400, "per month"),)

    free = create_http_client(1, 0)._call_budget
    paid = create_http_client(1, 0, quotas=monthly)._call_budget

    assert free is not None
    assert [w.quota for w in free._windows] == list(FREE_TIER_QUOTAS)
    assert paid is not None
    assert [w.quota for w in paid._windows] == list(monthly)
    assert create_http_client(1, 0, quotas=())._call_budget is None


def test_sends_a_connect_and_a_read_timeout():
    assert create_http_client(10, 0)._timeout == (3.05, 10)
    assert create_http_client(10, 0, connect_timeout_seconds=5)._timeout == (5, 10)
