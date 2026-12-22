from tests.conftest import LISBON, TOKYO, reading
from tests.fakes import FakeGeocoder, FakeProvider
from weather.collect.cities import DEFAULT_CITIES
from weather.collect.collector import WeatherCollector
from weather.models import City, CityFailure


def test_collects_the_predefined_cities_when_none_is_named():
    provider = FakeProvider()

    WeatherCollector(provider, FakeGeocoder()).collect()

    assert provider.requested == list(DEFAULT_CITIES)


def test_uses_known_coordinates_and_geocodes_only_unknown_names():
    provider = FakeProvider([reading(TOKYO, 15, 60, 3), reading(LISBON, 18, 70, 4)])

    collection = WeatherCollector(provider, FakeGeocoder(LISBON)).collect(["tokyo", "Lisbon"])

    assert [r.city.name for r in collection.readings] == ["Tokyo", "Lisbon"]
    assert collection.failures == []


def test_collects_a_repeated_city_once():
    provider = FakeProvider([reading(TOKYO, 15, 60, 3)])

    WeatherCollector(provider, FakeGeocoder()).collect(["Tokyo", " TOKYO "])

    assert provider.requested == [TOKYO]


def test_reports_unknown_cities_and_collects_the_rest():
    provider = FakeProvider([reading(TOKYO, 15, 60, 3)])

    collection = WeatherCollector(provider, FakeGeocoder()).collect(["Xanadu Prime", "Tokyo"])

    assert [r.city.name for r in collection.readings] == ["Tokyo"]
    assert collection.failures == [CityFailure("Xanadu Prime", "City not found")]


def test_reports_every_city_when_the_provider_is_down():
    collection = WeatherCollector(FakeProvider(down=True), FakeGeocoder()).collect(["Tokyo"])

    assert collection.readings == []
    assert collection.failures == [CityFailure("Tokyo", "Open-Meteo answered 503")]


def test_reports_a_city_when_the_geocoder_is_down():
    collector = WeatherCollector(FakeProvider(), FakeGeocoder(down=True))

    collection = collector.collect(["Lisbon"])

    assert collection.failures == [CityFailure("Lisbon", "Could not reach the geocoder")]


MOSCOW = next(city for city in DEFAULT_CITIES if city.name == "Moscow")


def test_a_geocoded_place_at_a_known_city_becomes_that_city():
    moskva = City("Moskva", 55.7522, 37.6156, "RU")
    provider = FakeProvider([reading(MOSCOW, -3, 90, 2)])

    collection = WeatherCollector(provider, FakeGeocoder(moskva)).collect(["Moskva"])

    assert provider.requested == [MOSCOW]
    assert collection.failures == []


def test_a_place_far_from_every_known_city_stays_itself():
    moscou_puerto_rico = City("Moscou", 18.14857, -65.43266, "PR")
    provider = FakeProvider()

    WeatherCollector(provider, FakeGeocoder(moscou_puerto_rico)).collect(["Moscou"])

    assert provider.requested == [moscou_puerto_rico]


def test_reuses_a_city_collected_before_without_geocoding_it_again():
    provider = FakeProvider([reading(LISBON, 18, 70, 4)])
    collector = WeatherCollector(provider, FakeGeocoder(down=True), known_cities=lambda: [LISBON])

    collection = collector.collect(["LISBON"])

    assert provider.requested == [LISBON]
    assert collection.failures == []
