from dataclasses import replace

import pytest

from tests.conftest import LONDON, SPRINGFIELD_IL, SPRINGFIELD_MO
from weather.collect.cities import DEFAULT_CITIES, CityDirectory, CityQuery, distance_km
from weather.models import City

PARIS = next(city for city in DEFAULT_CITIES if city.name == "Paris")


def test_measures_great_circle_distance():
    assert distance_km(PARIS, LONDON) == pytest.approx(344, abs=2)


def test_every_predefined_city_has_its_own_id():
    assert len({city.id for city in DEFAULT_CITIES}) == len(DEFAULT_CITIES)


def test_reads_a_name_and_what_narrows_it_down():
    query = CityQuery.parse(" Springfield ,  Illinois, us ")

    assert (query.text, query.name, query.qualifiers) == (
        "Springfield ,  Illinois, us",
        "Springfield",
        ("Illinois", "us"),
    )
    assert query.country_codes == ("US",)
    assert CityQuery.parse("Springfield, IL").country_codes == ("IL", "US")
    assert CityQuery.parse("Springfield").country_codes == ()


@pytest.mark.parametrize(
    ("text", "fits_illinois"),
    [
        ("Springfield", True),
        ("Springfield, US", True),
        ("springfield, united states", True),
        ("Springfield, illinois", True),
        ("Springfield, Illinois, US", True),
        ("Springfield, IL", True),
        ("springfield, il, us", True),
        ("Springfield, MO", False),
        ("Springfield, Missouri", False),
        ("Springfield, GB", False),
    ],
)
def test_qualifiers_name_the_country_or_the_region(text, fits_illinois):
    assert CityQuery.parse(text).matches(SPRINGFIELD_IL) is fits_illinois


def test_a_qualifier_fits_a_longer_region_name_ignoring_accents():
    berlin = next(city for city in DEFAULT_CITIES if city.name == "Berlin")
    paris = PARIS

    assert CityQuery.parse("Berlin, berlin").matches(berlin)  # "State of Berlin"
    assert CityQuery.parse("Paris, ile-de-france").matches(paris)  # "Île-de-France Region"


def test_finds_a_predefined_city_by_name_only_without_qualifiers():
    directory = CityDirectory(DEFAULT_CITIES)

    assert directory.predefined(CityQuery.parse("  rio de JANEIRO ")).name == "Rio de Janeiro"
    assert directory.predefined(CityQuery.parse("London, CA")) is None


def test_a_geocoded_place_with_a_known_id_is_the_known_city():
    moskva = City("geonames:524901", "Moskva", 55.7522, 37.6156, "RU")

    assert CityDirectory(DEFAULT_CITIES).canonical(moskva).name == "Moscow"


def test_namesakes_stay_apart():
    directory = CityDirectory([SPRINGFIELD_MO])

    assert directory.canonical(SPRINGFIELD_IL) == SPRINGFIELD_IL


def test_a_legacy_city_continues_under_its_id_and_gains_its_region_when_geocoded_nearby():
    legacy = City("legacy:lisbon", "Lisbon", 38.71667, -9.13333, "PT")
    geocoded = City("geonames:2267057", "Lisbon", 38.72509, -9.1498, "PT", "Portugal")
    far_away = City("geonames:1", "Lisbon", 41.4, -82.6, "US")  # Lisbon, Ohio

    directory = CityDirectory([legacy])

    assert directory.canonical(geocoded) == replace(geocoded, id="legacy:lisbon")
    assert directory.canonical(far_away) == far_away


def test_a_full_name_skips_a_region_that_only_repeats_the_city():
    asuncion = City("geonames:3439389", "Asunción", -25.3, -57.6, "PY", "Paraguay", "Asuncion")

    assert asuncion.label == "Asunción, Paraguay"
    assert SPRINGFIELD_IL.label == "Springfield, Illinois, United States"
