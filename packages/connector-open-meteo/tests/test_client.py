from datetime import UTC, datetime
from typing import Any

import pytest
import responses
from connector_sdk import HttpClient, InvalidResponseError, RetryPolicy

from open_meteo import (
    FORECAST_URL,
    GEOCODING_URL,
    Coordinates,
    CurrentConditions,
    OpenMeteoClient,
    Place,
    create_http_client,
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
            "temperature_2m": 15.0,
            "relative_humidity_2m": 60,
            "wind_speed_10m": 3.0,
            **current,
        },
    }


@responses.activate
def test_fetches_every_point_in_one_request(client):
    responses.get(FORECAST_URL, json=[answer(TOKYO), answer(LONDON, temperature_2m=12.0)])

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
    responses.get(FORECAST_URL, json=[unusable, answer(LONDON)])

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
        )
    ]
    assert responses.calls[0].request.params == {"name": "springfield", "count": "1"}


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


def test_counts_calls_against_the_free_tier_quotas():
    http = create_http_client(timeout_seconds=1, max_retries=0)

    assert http._call_budget is not None
    assert [(q.calls, q.per_seconds) for q in http._call_budget._quotas] == [
        (600, 60),
        (5_000, 3_600),
        (10_000, 86_400),
    ]
