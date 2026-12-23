"""The adapters, over a stand-in connector: they only map its answers to our models."""

from dataclasses import replace
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
import responses
from connector_sdk import InvalidResponseError, QuotaExhaustedError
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
def test_a_key_selects_the_customer_hosts_and_the_plan_s_allowance():
    responses.get("https://customer-geocoding-api.open-meteo.com/v1/search", json=GEOCODED)
    settings = Settings(_env_file=None, open_meteo_api_key="k3y", open_meteo_calls_per_month=1)
    geocoder = OpenMeteoGeocoder(open_meteo_client(settings))

    geocoder.search("Lisbon", 1)
    # The plan's allowance, not the free tier's 599 a minute: the second call does not fit.
    with pytest.raises(QuotaExhaustedError, match="per month"):
        geocoder.search("Porto", 1)

    (call,) = responses.calls
    assert parse_qs(urlsplit(call.request.url).query)["apikey"] == ["k3y"]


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
