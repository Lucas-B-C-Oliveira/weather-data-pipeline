from tests.conftest import LISBON, TOKYO, reading
from tests.fakes import FakeGeocoder, FakeProvider
from weather.cities import DEFAULT_CITIES
from weather.collector import WeatherCollector
from weather.models import CityFailure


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
