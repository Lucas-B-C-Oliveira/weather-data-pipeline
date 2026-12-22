from datetime import UTC, datetime

import pytest

from weather_pipeline.models import WeatherReading

OBSERVED_AT = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


@pytest.fixture
def readings() -> list[WeatherReading]:
    """The example from the exercise statement."""
    return [
        WeatherReading("New York", OBSERVED_AT, 10, 80, 5),
        WeatherReading("Tokyo", OBSERVED_AT, 15, 60, 3),
        WeatherReading("London", OBSERVED_AT, 12, 70, 4),
    ]
