"""Open-Meteo's raw JSON answers, for tests that go through HTTP (mocked) end to end."""

from datetime import datetime
from typing import Any

from tests.conftest import OBSERVED_AT, TOKYO
from weather.models import City


def forecast(
    city: City = TOKYO,
    *,
    observed_at: datetime = OBSERVED_AT,
    wind_unit: str = "m/s",
    **current: Any,
) -> dict[str, Any]:
    return {
        "latitude": city.latitude + 0.02,
        "longitude": city.longitude - 0.03,
        "current_units": {
            "temperature_2m": "°C",
            "relative_humidity_2m": "%",
            "wind_speed_10m": wind_unit,
        },
        "current": {
            "time": int(observed_at.timestamp()),
            "temperature_2m": 15.0,
            "relative_humidity_2m": 60,
            "wind_speed_10m": 3.0,
            **current,
        },
    }
