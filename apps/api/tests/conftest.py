from datetime import UTC, datetime

import pytest

from weather.models import City, WeatherReading

OBSERVED_AT = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)

NEW_YORK = City("New York", 40.7128, -74.0060, "US")
TOKYO = City("Tokyo", 35.6895, 139.6917, "JP")
LONDON = City("London", 51.5074, -0.1278, "GB")
LISBON = City("Lisbon", 38.71667, -9.13333, "PT")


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
