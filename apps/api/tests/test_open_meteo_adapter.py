"""The adapters, over a stand-in connector: they only map its answers to our models."""

from dataclasses import replace
from datetime import timedelta

import pytest
from connector_sdk import InvalidResponseError
from open_meteo import Coordinates, CurrentConditions, Place

from tests.conftest import LONDON, OBSERVED_AT, TOKYO
from weather.collect.adapters.open_meteo import OpenMeteoGeocoder, OpenMeteoWeatherProvider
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
