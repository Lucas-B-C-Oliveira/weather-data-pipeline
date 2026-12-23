import logging
from dataclasses import replace

import pytest
from connector_sdk import UpstreamRejectedError

from tests.conftest import (
    LISBON,
    SPRINGFIELD_IL,
    SPRINGFIELD_MA,
    SPRINGFIELD_MO,
    TOKYO,
    reading,
)
from tests.fakes import FakeGeocoder, FakeProvider
from weather.collect.cities import DEFAULT_CITIES, CityQuery
from weather.collect.collector import TimeLimit, WeatherCollector, exact_name_first
from weather.models import City, CityFailure, CityNames, CityResolution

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


def test_logs_what_open_meteo_answered_when_it_fails(caplog):
    class Rejecting:
        def fetch_current(self, cities):
            raise UpstreamRejectedError(
                "api.open-meteo.com/v1/forecast answered 400 (Bad Request)",
                status=400,
                body_excerpt='{"reason":"Cannot initialize WeatherVariable"}',
            )

    with caplog.at_level(logging.WARNING, logger="weather.collect.collector"):
        collection = WeatherCollector(Rejecting(), FakeGeocoder()).collect(["Tokyo"])

    assert (
        collection.failures[0].reason == "api.open-meteo.com/v1/forecast answered 400 (Bad Request)"
    )
    assert "status 400" in caplog.text
    assert "Cannot initialize WeatherVariable" in caplog.text


def test_logs_a_geocoding_failure_once_whatever_the_names_it_sinks(caplog):
    with caplog.at_level(logging.WARNING, logger="weather.collect.collector"):
        WeatherCollector(FakeProvider(), FakeGeocoder(down=True)).collect(["Lisbon", "Quito"])

    assert caplog.text.count("Open-Meteo geocoding failed") == 1


class SlowGeocoder(FakeGeocoder):
    """Each search takes 4 s of the clock the collection's time limit reads."""

    def __init__(self, clock: list[float], *places: City) -> None:
        super().__init__(*places)
        self._clock = clock

    def search(self, name, limit, country_code=None, *, qualifier=None):
        self._clock[0] += 4
        return super().search(name, limit, country_code, qualifier=qualifier)


def test_a_spent_time_limit_starts_no_new_call_and_says_so():
    now = [0.0]
    provider = FakeProvider([reading(LISBON, 18, 70, 4)])
    geocoder = SlowGeocoder(now, LISBON, SPRINGFIELD_MO)
    limit = TimeLimit(5, clock=lambda: now[0])

    collection = WeatherCollector(provider, geocoder).collect(
        ["Lisbon", "Springfield", "Quito"], time_limit=limit
    )

    # Lisbon (4 s) and Springfield (8 s) were searched; then the 5 s were spent.
    assert geocoder.searches == 2
    reason = "Not collected: the run's 5 s were spent"
    assert collection.failures[0] == CityFailure("Quito", reason)
    # Nor is the forecast fetched once the time is spent.
    assert provider.calls == 0
    assert {failure.reason for failure in collection.failures} == {reason}


def test_without_a_time_limit_every_name_is_tried():
    now = [0.0]
    geocoder = SlowGeocoder(now, LISBON)

    WeatherCollector(FakeProvider(), geocoder).collect(["Lisbon", "Quito", "Nairobi"])

    assert geocoder.searches == 3


def test_an_upstream_reason_is_stored_without_characters_the_database_refuses():
    class Garbled:
        def fetch_current(self, cities):
            raise UpstreamRejectedError("api.open-meteo.com said \x00 bad \ud800 thing")

    collection = WeatherCollector(Garbled(), FakeGeocoder()).collect(["Tokyo"])

    (failure,) = collection.failures
    assert failure.reason == "api.open-meteo.com said \ufffd bad \ufffd thing"


def _place(geonames: int, name: str, region: str, code: str, population: int | None) -> City:
    country = {
        "US": "United States",
        "ZA": "South Africa",
        "RO": "Romania",
        "DE": "Germany",
        "GB": "United Kingdom",
        "CA": "Canada",
        "BR": "Brazil",
        "PK": "Pakistan",
    }[code]
    return City(f"geonames:{geonames}", name, 0, 0, code, country, region, population=population)


# What Open-Meteo's geocoding answered live (2026-12-23), populated places in its order. It matches
# three or more characters by name prefix, as the fake does.
SPRINGS_ZA = _place(1018725, "Springs", "Gauteng", "ZA", 186394)
SPRINGFIELD_MO_LIVE = _place(4409896, "Springfield", "Missouri", "US", 170188)
SPRING_TX = _place(4733624, "Spring", "Texas", "US", 54298)
SPRING_RO = _place(667935, "Şpring", "Alba County", "RO", 2492)
LONDON_GB = _place(2643743, "London", "England", "GB", 8961989)
LONDON_CA = _place(6058560, "London", "Ontario", "CA", 422324)
LONDRINA = _place(3458449, "Londrina", "Paraná", "BR", 581382)
LOND_PK = _place(1370290, "Lond", "Khyber Pakhtunkhwa", "PK", None)
FRANKFURT_AM_MAIN = _place(2925533, "Frankfurt am Main", "Hesse", "DE", 650000)
FRANKFURT_BAVARIA = _place(2925536, "Frankfurt", "Bavaria", "DE", None)
FRANKFURT_ODER = _place(2925535, "Frankfurt (Oder)", "Brandenburg", "DE", 57107)
WASHINGTON_DC = _place(4140963, "Washington D.C.", "District of Columbia", "US", 689545)
WASHINGTON_PA = _place(5218069, "Washington", "Pennsylvania", "US", 13497)
WASHINGTON_IN = _place(4266586, "Washington", "Indiana", "US", 12078)
SPRINGFIELD_TOWNSHIP_NJ = _place(7259028, "Springfield Township", "New Jersey", "US", 16846)
SPRINGFIELD_NJ = _place(5104951, "Springfield", "New Jersey", "US", None)
SPRINGFIELD_DOWNTOWN_NJ = _place(5104952, "Springfield Downtown", "New Jersey", "US", 1520)
LIVE = FakeGeocoder(
    SPRINGS_ZA, SPRINGFIELD_MO_LIVE, SPRING_TX, SPRING_RO,
    LONDON_GB, LONDON_CA, LONDRINA, LOND_PK,
    FRANKFURT_AM_MAIN, FRANKFURT_BAVARIA, FRANKFURT_ODER,
    WASHINGTON_DC, WASHINGTON_PA, WASHINGTON_IN,
    SPRINGFIELD_TOWNSHIP_NJ, SPRINGFIELD_NJ, SPRINGFIELD_DOWNTOWN_NJ,
)  # fmt: skip


@pytest.mark.parametrize(
    ("asked", "collected", "by_name_alone"),
    [
        # The exact name, with 29 % of the prefix match's population: preferred.
        ("Spring", SPRING_TX, True),
        ("Spring, US", SPRING_TX, False),
        # The exact names have no population recorded, or 2 %: the first result stays.
        ("Frankfurt", FRANKFURT_AM_MAIN, False),
        ("Frankfurt, Germany", FRANKFURT_AM_MAIN, False),
        ("Washington", WASHINGTON_DC, False),
        ("Washington, US", WASHINGTON_DC, False),
        ("Springfield, New Jersey", SPRINGFIELD_TOWNSHIP_NJ, False),
        # A prefix of the predefined London: that city, which "London" alone finds.
        ("Lond", LONDON_GB, True),
    ],
)
def test_prefers_the_exact_name_unless_it_is_a_far_smaller_place(asked, collected, by_name_alone):
    collection = WeatherCollector(FakeProvider(), LIVE).collect([asked])

    (resolution,) = collection.resolutions
    assert resolution.city.id == collected.id
    assert resolution.city.resolves_by_name is by_name_alone


def test_a_place_bearing_another_name_is_never_named_bare():
    """Found from "Frankfurt", it is not what "Frankfurt am Main" alone was asked for."""
    collection = WeatherCollector(FakeProvider(), LIVE).collect(["Frankfurt"])

    (resolution,) = collection.resolutions
    assert CityNames([resolution.city])(resolution.city) == "Frankfurt am Main (Hesse, Germany)"


@pytest.mark.parametrize(
    ("first", "exact", "preferred"),
    [
        (100_000, 10_000, True),  # exactly the share
        (100_000, 9_999, False),
        (None, 1, True),  # the first's size unknown: any known size is evidence
        (100_000, None, False),
        (100_000, 0, False),
        (100_000, -50_000, False),
        (-1, 1, True),
        # Populations of any size compare exactly: a float product overflows past about 1e308.
        (10**400, 10**399, True),
        (10**400, 10**399 - 1, False),
    ],
)
def test_exact_name_first_needs_a_known_population_of_a_tenth(first, exact, preferred):
    query = CityQuery.parse("Spring")
    places = [replace(SPRINGS_ZA, population=first), replace(SPRING_TX, population=exact)]

    assert (exact_name_first(query, places)[0].name == "Spring") is preferred
