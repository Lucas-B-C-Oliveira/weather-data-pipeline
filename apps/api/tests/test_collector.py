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


def test_two_namesakes_are_two_cities():
    provider = FakeProvider()
    geocoder = FakeGeocoder(SPRINGFIELD_MO, SPRINGFIELD_IL)

    WeatherCollector(provider, geocoder).collect(
        ["Springfield", "springfield, Illinois", "SPRINGFIELD"]
    )

    assert provider.requested == [SPRINGFIELD_MO, SPRINGFIELD_IL]
    # One search per name and qualifier: "Springfield" twice is searched once.
    assert geocoder.queries == [("Springfield", None, None), ("springfield", "Illinois", None)]


def test_a_qualifier_finds_a_namesake_beyond_the_geocoder_s_first_results():
    """Twelve Springfields rank before Vermont's: the qualifier goes to the geocoder, which
    filters before it limits its results, so Vermont is found."""
    others = [
        City(f"geonames:{n}", "Springfield", 40, -90, "US", "United States", f"State {n}")
        for n in range(12)
    ]
    vermont = City(
        "geonames:5241423", "Springfield", 43.3, -72.48, "US", "United States", "Vermont"
    )
    provider = FakeProvider()
    geocoder = FakeGeocoder(*others, vermont)
    collector = WeatherCollector(provider, geocoder)

    collector.collect(["Springfield, Vermont"])
    by_state_code = collector.collect(["Springfield, VT"])

    assert provider.requested == [vermont]
    assert by_state_code.resolutions[0].city == vermont
    assert geocoder.queries == [
        ("Springfield", "Vermont", None),
        ("Springfield", "VT", None),
    ]


def test_a_two_letter_code_that_is_also_a_us_state_is_tried_as_a_country():
    haifa = City("geonames:294801", "Haifa", 32.8, 34.99, "IL", "Israel", "Haifa District")
    provider = FakeProvider()
    geocoder = FakeGeocoder(haifa)

    WeatherCollector(provider, geocoder).collect(["Haifa, IL"])

    assert provider.requested == [haifa]
    assert geocoder.queries == [("Haifa", "IL", None), ("Haifa", None, "IL")]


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
    assert failure.reason == "No Springfield in Texas"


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


def test_a_legacy_city_named_as_requested_moves_to_a_known_city_s_id():
    """Stored as "Moskva" before ids; "Moskva" now geocodes to Moscow, a predefined city."""
    legacy = City("legacy:moskva", "Moskva", 55.75, 37.62, "RU")

    class Geocoder:
        """Answers with the English name, as GeoNames does, whatever name was searched."""

        def search(
            self, name: str, limit: int, country_code: str | None = None, *, qualifier=None
        ) -> list[City]:
            return [City(MOSCOW.id, "Moscow", 55.7522, 37.6156, "RU")]

    provider = FakeProvider([reading(MOSCOW, -3, 90, 2)])
    collector = WeatherCollector(provider, Geocoder(), known_cities=lambda: [legacy])

    collection = collector.collect(["Moskva"])

    assert provider.requested == [MOSCOW]
    assert collection.supersedes == {MOSCOW.id: "legacy:moskva"}


def test_a_legacy_city_with_a_predefined_name_moves_without_geocoding():
    legacy = City("legacy:tokyo", "Tokyo", 35.69, 139.69, "JP")
    provider = FakeProvider([reading(TOKYO, 15, 60, 3)])
    geocoder = FakeGeocoder()
    collector = WeatherCollector(provider, geocoder, known_cities=lambda: [legacy])

    assert collector.collect(["Tokyo"]).supersedes == {TOKYO.id: "legacy:tokyo"}
    assert collector.collect().supersedes == {TOKYO.id: "legacy:tokyo"}
    assert geocoder.searches == 0


def test_a_legacy_city_far_from_the_place_found_stays_itself():
    # The legacy Springfield was Massachusetts; the name alone now finds Missouri.
    legacy = City("legacy:springfield", "Springfield", 42.1, -72.59, "US")
    provider = FakeProvider([reading(SPRINGFIELD_MO, 20, 50, 2)])
    collector = WeatherCollector(provider, SPRINGFIELDS, known_cities=lambda: [legacy])

    assert collector.collect(["Springfield"]).supersedes == {}


def test_marks_the_cities_their_name_alone_found():
    provider = FakeProvider(
        [
            reading(TOKYO, 15, 60, 3),
            reading(SPRINGFIELD_MO, 20, 50, 2),
            reading(SPRINGFIELD_IL, 18, 55, 6),
        ]
    )
    collector = WeatherCollector(provider, SPRINGFIELDS)

    collection = collector.collect(["Tokyo", "Springfield", "Springfield, IL"])

    found_alone = {r.city.id: r.city.resolves_by_name for r in collection.readings}
    # Tokyo is predefined; "Springfield" alone found Missouri; Illinois took a qualifier.
    assert found_alone == {TOKYO.id: True, SPRINGFIELD_MO.id: True, SPRINGFIELD_IL.id: False}
    assert [r.city.resolves_by_name for r in collection.resolutions] == [True, True, False]
