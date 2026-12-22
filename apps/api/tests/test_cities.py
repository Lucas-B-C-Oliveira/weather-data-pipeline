import pytest

from weather.collect.cities import DEFAULT_CITIES, CityDirectory, distance_km
from weather.models import City

PARIS = City("Paris", 48.8566, 2.3522, "FR")
LONDON = City("London", 51.5074, -0.1278, "GB")


def test_measures_great_circle_distance():
    assert distance_km(PARIS, LONDON) == pytest.approx(344, abs=2)


def test_finds_a_city_by_name_ignoring_case_and_spaces():
    assert CityDirectory(DEFAULT_CITIES).find("  rio de JANEIRO ").name == "Rio de Janeiro"


def test_snaps_a_nearby_place_to_the_known_city():
    paris_centre = City("Paris 1er", 48.8606, 2.3376, "FR")

    assert CityDirectory([PARIS]).same_place_as(paris_centre) == PARIS


def test_keeps_a_distant_place_with_the_same_name_apart():
    paris_texas = City("Paris", 33.6609, -95.5555, "US")

    assert CityDirectory([PARIS]).same_place_as(paris_texas) == paris_texas
