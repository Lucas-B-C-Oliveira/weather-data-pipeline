"""The adapters, over a stand-in connector: they only map its answers to our models."""

from dataclasses import replace
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
import responses
from connector_sdk import InvalidResponseError
from open_meteo import Coordinates, CurrentConditions, Place

from tests.conftest import LONDON, OBSERVED_AT, TOKYO
from weather.collect.adapters.open_meteo import (
    OpenMeteoGeocoder,
    OpenMeteoWeatherProvider,
    open_meteo_client,
)
from weather.config import Settings
from weather.models import City, CityFailure, WeatherReading

NOW = OBSERVED_AT + timedelta(minutes=5)


def conditions(city: City = TOKYO, **overrides) -> CurrentConditions:
    at = Coordinates(city.latitude, city.longitude)
    return replace(
        CurrentConditions(
            requested=at,
            answered=at,
            observed_at=OBSERVED_AT,
            temperature_c=15.0,
            relative_humidity_percent=60.0,
            wind_speed_mps=3.0,
        ),
        **overrides,
    )


class FakeClient:
    def __init__(self, answers=(), places=()) -> None:
        self._answers = list(answers)
        self._places = list(places)
        self.asked: list[Coordinates] = []

    def current_conditions(self, points):
        self.asked = list(points)
        return self._answers

    def search_places(self, name, limit, country_code=None, *, qualifier=None):
        self.searched = (name, limit, country_code, qualifier)
        return self._places[:limit]


def provider(*answers) -> tuple[OpenMeteoWeatherProvider, FakeClient]:
    client = FakeClient(answers)
    return OpenMeteoWeatherProvider(client, clock=lambda: NOW), client  # type: ignore[arg-type]


def test_maps_conditions_to_readings():
    weather, client = provider(conditions(TOKYO))

    collection = weather.fetch_current([TOKYO])

    assert client.asked == [Coordinates(TOKYO.latitude, TOKYO.longitude)]
    assert collection.readings == [WeatherReading(TOKYO, OBSERVED_AT, 15.0, 60.0, 3.0)]
    assert collection.failures == []


def test_reports_an_unusable_answer_as_a_failure_and_keeps_the_rest():
    weather, _ = provider(
        InvalidResponseError("Open-Meteo used an unknown unit: kn/h"), conditions(LONDON)
    )

    collection = weather.fetch_current([TOKYO, LONDON])

    assert [r.city for r in collection.readings] == [LONDON]
    assert collection.failures == [
        CityFailure("Tokyo, Japan", "Open-Meteo used an unknown unit: kn/h")
    ]


@pytest.mark.parametrize(
    ("overrides", "issue"),
    [
        pytest.param({"relative_humidity_percent": 140.0}, "Humidity 140 %", id="humidity"),
        pytest.param({"temperature_c": 71.5}, "Temperature 71.5 °C", id="temperature"),
        pytest.param({"wind_speed_mps": -1.0}, "Wind speed -1 m/s", id="negative wind"),
        pytest.param(
            {"answered": Coordinates(LONDON.latitude, LONDON.longitude)},
            "km away from the city",
            id="another place",
        ),
        pytest.param({"observed_at": NOW - timedelta(hours=5)}, "older than", id="stale"),
        pytest.param({"observed_at": NOW + timedelta(hours=2)}, "in the future", id="future"),
    ],
)
def test_keeps_a_suspect_reading_and_says_why(overrides, issue):
    weather, _ = provider(conditions(TOKYO, **overrides))

    (reading,) = weather.fetch_current([TOKYO]).readings

    assert len(reading.issues) == 1
    assert issue in reading.issues[0]


def test_maps_places_to_cities_identified_by_their_geonames_id():
    places = [
        Place(4250542, "Springfield", Coordinates(39.8, -89.6), "US", "United States", "Illinois")
    ]
    client = FakeClient(places=places)
    geocoder = OpenMeteoGeocoder(client)  # type: ignore[arg-type]

    assert geocoder.search("springfield", limit=1, country_code="US", qualifier="IL") == [
        City("geonames:4250542", "Springfield", 39.8, -89.6, "US", "United States", "Illinois")
    ]
    # The qualifier goes to the connector, which sends it to Open-Meteo.
    assert client.searched == ("springfield", 1, "US", "IL")


GEOCODED = {"results": [{"id": 1, "name": "Lisbon", "latitude": 38.7, "longitude": -9.1,
                         "country_code": "PT", "feature_code": "PPLC"}]}  # fmt: skip


@responses.activate
def test_uses_the_free_api_without_a_key():
    responses.get("https://geocoding-api.open-meteo.com/v1/search", json=GEOCODED)

    OpenMeteoGeocoder(open_meteo_client(Settings(_env_file=None))).search("Lisbon", 1)

    (call,) = responses.calls
    assert "apikey" not in call.request.url


@responses.activate
def test_a_key_selects_the_customer_hosts_and_counts_no_local_quota():
    responses.get("https://customer-geocoding-api.open-meteo.com/v1/search", json=GEOCODED)
    settings = Settings(_env_file=None, open_meteo_api_key="k3y")
    client = open_meteo_client(settings)
    geocoder = OpenMeteoGeocoder(client)

    geocoder.search("Lisbon", 1)

    # Open-Meteo counts a plan's allowance per billing month and answers 403 past it: no local
    # budget that would drift from that count.
    assert client._http_client._call_budget is None
    (call,) = responses.calls
    # The key goes in a header, never in the URL (which logs and proxies keep).
    assert call.request.headers["x-api-key"] == "k3y"
    assert "k3y" not in call.request.url
    assert "apikey" not in parse_qs(urlsplit(call.request.url).query)


@responses.activate
def test_endpoints_can_point_elsewhere():
    responses.get("https://open-meteo.internal/v1/search", json=GEOCODED)
    settings = Settings(
        _env_file=None, open_meteo_geocoding_url="https://open-meteo.internal/v1/search"
    )

    OpenMeteoGeocoder(open_meteo_client(settings)).search("Lisbon", 1)

    assert len(responses.calls) == 1


def test_the_key_is_a_secret_never_shown():
    settings = Settings(_env_file=None, open_meteo_api_key="k3y")

    assert "k3y" not in repr(settings)


def test_a_value_that_is_not_a_number_fails_its_city_and_keeps_the_others():
    weather, _ = provider(conditions(TOKYO, temperature_c=float("nan")), conditions(LONDON))

    collection = weather.fetch_current([TOKYO, LONDON])

    assert [r.city for r in collection.readings] == [LONDON]
    assert collection.failures == [
        CityFailure(TOKYO.label, "Open-Meteo sent a value that is not a usable number")
    ]


def test_a_place_with_a_control_character_is_left_out():
    """PostgreSQL could not store it, and the whole run's save would fail."""
    places = [
        Place(1, "Bad\x00Town", Coordinates(1, 1), "US", "United States", "Ohio"),
        Place(2, "Goodtown", Coordinates(2, 2), "US", "United\x00States", "Ohio"),
        Place(3, "Goodtown", Coordinates(3, 3), "US", "United States", "Ohio"),
    ]
    geocoder = OpenMeteoGeocoder(FakeClient(places=places))  # type: ignore[arg-type]

    assert [city.id for city in geocoder.search("Goodtown", limit=5)] == ["geonames:3"]


def test_a_value_whose_conversion_is_not_a_number_fails_its_city():
    """1e308 °C is a float, but its °F is infinite: unusable for the API's numbers."""
    weather, _ = provider(conditions(TOKYO, temperature_c=1e308), conditions(LONDON))

    collection = weather.fetch_current([TOKYO, LONDON])

    assert [r.city for r in collection.readings] == [LONDON]
    assert collection.failures[0].city == TOKYO.label


@pytest.mark.parametrize(
    "overrides",
    [
        {"relative_humidity_percent": 1.7e308},
        {"temperature_c": 1e300},
        {"wind_speed_mps": 8e307},
        {"temperature_c": -2e6},
    ],
)
def test_a_value_of_impossible_size_fails_its_city(overrides):
    """A corrupted number, not a doubtful one: past a million in any unit, no weather is close."""
    weather, _ = provider(conditions(TOKYO, **overrides), conditions(LONDON))

    collection = weather.fetch_current([TOKYO, LONDON])

    assert [r.city for r in collection.readings] == [LONDON]
    assert collection.failures[0].reason == "Open-Meteo sent a value that is not a usable number"


def test_a_doubtful_value_is_kept_and_flagged_not_failed():
    weather, _ = provider(conditions(TOKYO, relative_humidity_percent=150.0))

    (reading,) = weather.fetch_current([TOKYO]).readings

    assert reading.humidity_percent == 150.0
    assert reading.issues


def test_a_place_with_a_lone_surrogate_is_left_out():
    places = [
        Place(1, "Lis\ud800bon", Coordinates(1, 1), "PT", "Portugal", "Lisbon"),
        Place(2, "Lisbon", Coordinates(2, 2), "PT", "Portugal", "Lisbon"),
    ]
    geocoder = OpenMeteoGeocoder(FakeClient(places=places))  # type: ignore[arg-type]

    assert [city.id for city in geocoder.search("Lisbon", limit=5)] == ["geonames:2"]
