from datetime import UTC, datetime

import pytest

from weather.collect.cities import DEFAULT_CITIES
from weather.models import City, WeatherReading

OBSERVED_AT = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)

PREDEFINED = {city.name: city for city in DEFAULT_CITIES}
NEW_YORK = PREDEFINED["New York"]
TOKYO = PREDEFINED["Tokyo"]
LONDON = PREDEFINED["London"]
LISBON = City("geonames:2267057", "Lisbon", 38.71667, -9.13333, "PT", "Portugal", "Lisbon District")
# Namesakes: one name, three cities.
SPRINGFIELD_MO = City(
    "geonames:4409896", "Springfield", 37.21533, -93.29824, "US", "United States", "Missouri"
)
SPRINGFIELD_IL = City(
    "geonames:4250542", "Springfield", 39.80172, -89.64371, "US", "United States", "Illinois"
)
SPRINGFIELD_MA = City(
    "geonames:4951788", "Springfield", 42.10148, -72.58981, "US", "United States", "Massachusetts"
)


def reading(
    city: City,
    temperature_c: float,
    humidity_percent: float,
    wind_speed_mps: float,
    observed_at: datetime = OBSERVED_AT,
) -> WeatherReading:
    return WeatherReading(city, observed_at, temperature_c, humidity_percent, wind_speed_mps)


@pytest.fixture
def readings() -> list[WeatherReading]:
    """The example output of the exercise."""
    return [
        reading(NEW_YORK, 10, 80, 5),
        reading(TOKYO, 15, 60, 3),
        reading(LONDON, 12, 70, 4),
    ]
