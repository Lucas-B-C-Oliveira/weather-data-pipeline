import pytest

from tests.conftest import LONDON, SPRINGFIELD_IL, SPRINGFIELD_MO
from weather.collect.cities import (
    DEFAULT_CITIES,
    CityDirectory,
    CityQuery,
    city_names,
    distance_km,
)
from weather.models import City, CityNames

PARIS = next(city for city in DEFAULT_CITIES if city.name == "Paris")


def test_measures_great_circle_distance():
    assert distance_km(PARIS, LONDON) == pytest.approx(344, abs=2)


def test_the_predefined_cities_are_the_exercise_s_list_with_its_coordinates():
    # The "Attached City List" of the exercise's PDF, in its order.
    attached = [
        ("New York", 40.7128, -74.0060),
        ("Tokyo", 35.6895, 139.6917),
        ("London", 51.5074, -0.1278),
        ("Paris", 48.8566, 2.3522),
        ("Berlin", 52.5200, 13.4050),
        ("Sydney", -33.8688, 151.2093),
        ("Mumbai", 19.0760, 72.8777),
        ("Cape Town", -33.9249, 18.4241),
        ("Moscow", 55.7558, 37.6173),
        ("Rio de Janeiro", -22.9068, -43.1729),
    ]

    assert [(city.name, city.latitude, city.longitude) for city in DEFAULT_CITIES] == attached


def test_every_predefined_city_has_its_own_id():
    assert len({city.id for city in DEFAULT_CITIES}) == len(DEFAULT_CITIES)


def test_reads_a_name_and_what_narrows_it_down():
    query = CityQuery.parse(" Springfield ,  Illinois, us ")

    assert (query.text, query.name, query.qualifiers) == (
        "Springfield ,  Illinois, us",
        "Springfield",
        ("Illinois", "us"),
    )


def test_sends_the_qualifier_to_the_geocoder_and_tries_a_two_letter_code_as_a_country():
    def searches(text: str) -> list[tuple[str, str | None, str | None]]:
        return [(s.name, s.qualifier, s.country_code) for s in CityQuery.parse(text).searches()]

    assert searches("Springfield") == [("Springfield", None, None)]
    assert searches("Springfield, Vermont") == [("Springfield", "Vermont", None)]
    # "IL" is Illinois to Open-Meteo; if nothing fits there, Israel.
    assert searches("Haifa, il") == [("Haifa", "il", None), ("Haifa", None, "IL")]
    assert searches("Springfield, Illinois, US") == [
        ("Springfield", "Illinois", None),
        ("Springfield", "Illinois", "US"),
    ]
    assert searches("Springfield, Hampden County, Massachusetts") == [
        ("Springfield", "Hampden County", None)
    ]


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


def test_a_legacy_city_geocoded_nearby_is_superseded_by_its_geonames_id():
    legacy = City("legacy:lisbon", "Lisbon", 38.71667, -9.13333, "PT")
    geocoded = City("geonames:2267057", "Lisbon", 38.72509, -9.1498, "PT", "Portugal")
    far_away = City("geonames:1", "Lisbon", 41.4, -82.6, "US")  # Lisbon, Ohio

    directory = CityDirectory([legacy])

    assert directory.canonical(geocoded) == geocoded
    assert directory.canonical(far_away) == far_away
    assert directory.supersedes == {"geonames:2267057": "legacy:lisbon"}


def test_a_full_name_skips_a_region_that_only_repeats_the_city():
    asuncion = City("geonames:3439389", "Asunción", -25.3, -57.6, "PY", "Paraguay", "Asuncion")

    assert asuncion.label == "Asunción, Paraguay"
    assert SPRINGFIELD_IL.label == "Springfield, Illinois, United States"


PARIS_TEXAS = City("geonames:4717560", "Paris", 33.66094, -95.55551, "US", "United States", "Texas")


class TestCityNames:
    """One rule names a city everywhere: the API, the CSV, the charts, the script, the web app."""

    def test_a_city_its_name_alone_finds_and_no_namesake_shares_keeps_its_name(self):
        names = city_names()

        assert [names(city) for city in DEFAULT_CITIES] == [c.name for c in DEFAULT_CITIES]

    def test_a_city_found_only_through_a_qualifier_is_qualified_even_alone(self):
        # "Paris, US" on its own: "Paris" alone would be Paris, France.
        assert CityNames([PARIS_TEXAS])(PARIS_TEXAS) == "Paris (Texas, United States)"

    def test_a_known_namesake_qualifies_both(self):
        names = city_names([PARIS_TEXAS])

        assert names(PARIS) == "Paris (Île-de-France Region, France)"
        assert names(PARIS_TEXAS) == "Paris (Texas, United States)"

    def test_names_ignore_case_and_accents_when_they_compare(self):
        sao_paulo = City(
            "geonames:3448439", "São Paulo", 0, 0, "BR", "Brazil", resolves_by_name=True
        )
        other = City(
            "geonames:1", "Sao Paulo", 0, 0, "BR", "Brazil", "Bahia", resolves_by_name=True
        )

        assert CityNames([sao_paulo, other])(sao_paulo) == "São Paulo (Brazil)"

    def test_namesakes_in_one_region_are_told_apart_by_id(self):
        a = City("geonames:1", "Springfield", 0, 0, "US", "United States", "Ohio")
        b = City("geonames:2", "Springfield", 1, 1, "US", "United States", "Ohio")

        assert CityNames([a, b])(a) == "Springfield (Ohio, United States, geonames:1)"

    def test_a_city_with_nothing_to_qualify_it_shows_its_id(self):
        bare = City("legacy:x", "X", 0, 0)

        assert CityNames([bare])(bare) == "X (legacy:x)"

    def test_a_copy_without_the_flag_is_named_as_the_known_city(self):
        """An old run's record of a city predates the flag: the stored city has it."""
        stored = City(PARIS_TEXAS.id, "Paris", 0, 0, "US", "United States", "Texas", True)

        assert CityNames([stored])(PARIS_TEXAS) == "Paris"

    def test_places_that_are_not_stored_can_be_named_among_themselves(self):
        names = city_names().including([PARIS_TEXAS])

        assert names(PARIS) == "Paris (Île-de-France Region, France)"


@pytest.mark.parametrize(
    ("a", "b", "km"),
    [
        # Antipodes: rounding puts the haversine term at 1.0000000000000002.
        ((86.9738, 33.5461), (-86.9738, -146.4539), 20015),
        # The same point written past the poles: the term rounds to -1.1e-16.
        ((35.6895, 139.6917), (144.3105, 319.6917), 0),
    ],
)
def test_distance_never_fails_on_rounding_at_the_ends_of_its_range(a, b, km):
    here = City("a", "A", *a)
    there = City("b", "B", *b)

    assert distance_km(here, there) == pytest.approx(km, abs=1)
