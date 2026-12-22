"""What the connector returns: Open-Meteo's answers, validated and in metric units.

These belong to Open-Meteo, not to any project. A project maps them to its own models in an adapter.
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Coordinates:
    latitude: float
    longitude: float


@dataclass(frozen=True, slots=True)
class CurrentConditions:
    """The current weather at one point, in °C, % and m/s, observed at a UTC instant."""

    requested: Coordinates
    # Open-Meteo answers for the centre of its model's grid cell, a few kilometres away.
    answered: Coordinates
    observed_at: datetime
    temperature_c: float
    relative_humidity_percent: float
    wind_speed_mps: float


@dataclass(frozen=True, slots=True)
class Place:
    """A geocoding match. Many places share a name: `geonames_id` tells them apart."""

    geonames_id: int
    name: str
    coordinates: Coordinates
    country_code: str | None
    country: str | None = None
    # The first-level division: a state, province or region, such as "Illinois".
    region: str | None = None
