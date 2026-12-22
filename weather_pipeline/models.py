"""Domain models shared by every layer. They know nothing about any API."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class City:
    name: str
    latitude: float
    longitude: float


@dataclass(frozen=True, slots=True)
class WeatherReading:
    """One observation, always in metric units and UTC."""

    city: str
    observed_at: datetime
    temperature_c: float
    humidity_percent: float
    wind_speed_ms: float
