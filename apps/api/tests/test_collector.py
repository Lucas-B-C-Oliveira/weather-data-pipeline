from tests.conftest import (
    LISBON,
    SPRINGFIELD_IL,
    SPRINGFIELD_MA,
    SPRINGFIELD_MO,
    TOKYO,
    reading,
)
from tests.fakes import FakeGeocoder, FakeProvider
from weather.collect.cities import DEFAULT_CITIES
from weather.collect.collector import WeatherCollector
from weather.models import City, CityFailure, CityResolution

# In the geocoder's order: the best match first.
SPRINGFIELDS = FakeGeocoder(SPRINGFIELD_MO, SPRINGFIELD_IL, SPRINGFIELD_MA)


def test_collects_the_predefined_cities_when_none_is_named():
    provider = FakeProvider()

    collection = WeatherCollector(provider, FakeGeocoder()).collect()

    assert provider.requested == list(DEFAULT_CITIES)
    assert [r.city for r in collection.resolutions] == list(DEFAULT_CITIES)


def test_uses_known_coordinates_and_geocodes_only_unknown_names():
    provider = FakeProvider([reading(TOKYO, 15, 60, 3), reading(LISBON, 18, 70, 4)])

    collection = WeatherCollector(provider, FakeGeocoder(LISBON)).collect(["tokyo", "Lisbon"])

    assert [r.city.name for r in collection.readings] == ["Tokyo", "Lisbon"]
    assert collection.failures == []
    assert collection.resolutions == [
        CityResolution("tokyo", TOKYO),
        CityResolution("Lisbon", LISBON),
    ]


def test_collects_a_repeated_city_once():
    provider = FakeProvider([reading(TOKYO, 15, 60, 3)])

    WeatherCollector(provider, FakeGeocoder()).collect(["Tokyo", " TOKYO "])

    assert provider.requested == [TOKYO]


def test_picks_the_best_namesake_and_keeps_the_others_as_alternatives():
    provider = FakeProvider()

    collection = WeatherCollector(provider, SPRINGFIELDS).collect(["Springfield"])

    assert provider.requested == [SPRINGFIELD_MO]
    assert collection.resolutions == [
        CityResolution("Springfield", SPRINGFIELD_MO, (SPRINGFIELD_IL, SPRINGFIELD_MA))
    ]


def test_a_region_or_country_picks_one_namesake():
    provider = FakeProvider()

    collection = WeatherCollector(provider, SPRINGFIELDS).collect(
        ["Springfield, Illinois", "springfield, massachusetts, us"]
    )

    assert provider.requested == [SPRINGFIELD_IL, SPRINGFIELD_MA]
    assert collection.resolutions[0].alternatives == ()


def test_two_namesakes_are_two_cities_found_with_one_search():
    provider = FakeProvider()
    geocoder = FakeGeocoder(SPRINGFIELD_MO, SPRINGFIELD_IL)

    WeatherCollector(provider, geocoder).collect(["Springfield", "springfield, Illinois"])

    assert provider.requested == [SPRINGFIELD_MO, SPRINGFIELD_IL]
    assert geocoder.searches == 1


def test_a_country_code_finds_a_namesake_beyond_the_first_matches():
    elsewhere = [
        City(f"geonames:{n}", "Lisbon", 38.7, -9.1, "PT", None, f"Region {n}") for n in range(10)
    ]
    lisbon_ohio = City("geonames:5160315", "Lisbon", 40.77, -80.77, "US", None, "Ohio")
    provider = FakeProvider()

    WeatherCollector(provider, FakeGeocoder(*elsewhere, lisbon_ohio)).collect(["Lisbon, US"])

    assert provider.requested == [lisbon_ohio]


def test_a_qualifier_that_fits_no_namesake_says_what_exists():
    collection = WeatherCollector(FakeProvider(), SPRINGFIELDS).collect(["Springfield, Texas"])

    (failure,) = collection.failures
    assert failure.city == "Springfield, Texas"
    assert failure.reason.startswith("No Springfield in Texas. Found: Springfield, Missouri")


def test_reports_unknown_cities_and_collects_the_rest():
    provider = FakeProvider([reading(TOKYO, 15, 60, 3)])

    collection = WeatherCollector(provider, FakeGeocoder()).collect(["Xanadu Prime", "Tokyo"])

    assert [r.city.name for r in collection.readings] == ["Tokyo"]
    assert collection.failures == [CityFailure("Xanadu Prime", "City not found")]


def test_reports_every_city_when_the_provider_is_down():
    collection = WeatherCollector(FakeProvider(down=True), FakeGeocoder()).collect(["Tokyo"])

    assert collection.readings == []
    assert collection.failures == [CityFailure("Tokyo, Japan", "Open-Meteo answered 503")]


def test_reports_a_city_when_the_geocoder_is_down():
    collector = WeatherCollector(FakeProvider(), FakeGeocoder(down=True))

    collection = collector.collect(["Lisbon"])

    assert collection.failures == [CityFailure("Lisbon", "Could not reach the geocoder")]


MOSCOW = next(city for city in DEFAULT_CITIES if city.name == "Moscow")


def test_a_geocoded_place_with_a_predefined_id_becomes_that_city():
    moskva = City(MOSCOW.id, "Moskva", 55.7522, 37.6156, "RU")
    provider = FakeProvider([reading(MOSCOW, -3, 90, 2)])

    collection = WeatherCollector(provider, FakeGeocoder(moskva)).collect(["Moskva"])

    assert provider.requested == [MOSCOW]
    assert collection.failures == []


def test_a_namesake_of_a_predefined_city_stays_itself():
    paris_texas = City("geonames:4717560", "Paris", 33.66094, -95.55551, "US", None, "Texas")
    provider = FakeProvider()

    WeatherCollector(provider, FakeGeocoder(paris_texas)).collect(["Paris, Texas"])

    assert provider.requested == [paris_texas]


def test_collects_a_known_city_without_the_geocoder_when_only_one_fits():
    provider = FakeProvider([reading(LISBON, 18, 70, 4)])
    collector = WeatherCollector(provider, FakeGeocoder(down=True), known_cities=lambda: [LISBON])

    collection = collector.collect(["LISBON"])

    assert provider.requested == [LISBON]
    assert collection.failures == []


def test_never_guesses_between_known_namesakes_without_the_geocoder():
    collector = WeatherCollector(
        FakeProvider(),
        FakeGeocoder(down=True),
        known_cities=lambda: [SPRINGFIELD_MO, SPRINGFIELD_IL],
    )

    assert collector.collect(["Springfield"]).failures == [
        CityFailure("Springfield", "Could not reach the geocoder")
    ]
    assert collector.collect(["Springfield, Illinois"]).resolutions == [
        CityResolution("Springfield, Illinois", SPRINGFIELD_IL)
    ]


def test_stops_geocoding_once_the_geocoder_is_unreachable():
    geocoder = FakeGeocoder(down=True)

    collection = WeatherCollector(FakeProvider(), geocoder).collect(["Lisbon", "Nairobi", "Quito"])

    assert geocoder.searches == 1
    assert [f.reason for f in collection.failures] == ["Could not reach the geocoder"] * 3


def test_a_collected_legacy_city_takes_its_geonames_id():
    legacy = City("legacy:lisbon", "Lisbon", 38.71667, -9.13333, "PT")
    provider = FakeProvider([reading(LISBON, 18, 70, 4)])
    collector = WeatherCollector(provider, FakeGeocoder(LISBON), known_cities=lambda: [legacy])

    collection = collector.collect(["Lisbon"])

    assert provider.requested == [LISBON]
    assert collection.supersedes == {LISBON.id: "legacy:lisbon"}


def test_a_legacy_city_keeps_its_id_while_its_weather_is_not_collected():
    legacy = City("legacy:lisbon", "Lisbon", 38.71667, -9.13333, "PT")
    collector = WeatherCollector(
        FakeProvider(), FakeGeocoder(LISBON), known_cities=lambda: [legacy]
    )

    assert collector.collect(["Lisbon"]).supersedes == {}
