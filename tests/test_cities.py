from weather_pipeline.cities import DEFAULT_CITIES, resolve_cities
from weather_pipeline.errors import CityNotFoundError
from weather_pipeline.models import City

LISBON = City("Lisbon", 38.72509, -9.1498)


class FakeGeocoder:
    def __init__(self) -> None:
        self.requested_names: list[str] = []

    def locate(self, city_name: str) -> City:
        self.requested_names.append(city_name)
        if city_name.casefold() != "lisbon":
            raise CityNotFoundError(city_name)
        return LISBON


def test_default_list_has_the_ten_cities_the_exercise_requires():
    assert len({city.name for city in DEFAULT_CITIES}) >= 10


def test_geocodes_only_unknown_cities():
    geocoder = FakeGeocoder()

    cities = resolve_cities(["tokyo", "Lisbon"], geocoder)

    assert [city.name for city in cities] == ["Tokyo", "Lisbon"]
    assert geocoder.requested_names == ["Lisbon"]


def test_skips_cities_that_do_not_exist_and_duplicates():
    cities = resolve_cities(["Atlantis", "Lisbon", "lisbon"], FakeGeocoder())

    assert cities == [LISBON]
