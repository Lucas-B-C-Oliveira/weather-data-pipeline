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
    """The current weather at one point, in °C, % and m/s: weather-model values, not a station's
    measurements.

    Open-Meteo: "Current conditions are based on 15-minutely weather model data"
    (open-meteo.com/en/docs). Such data exists for Central Europe and North America; elsewhere it
    is "interpolated from hourly model output", and the models themselves run every 1 to 3 hours
    (regional) or 6 hours (global) (open-meteo.com/en/features).
    """

    requested: Coordinates
    # Open-Meteo answers for the centre of its model's grid cell, a few kilometres away.
    answered: Coordinates
    # The UTC instant the values are valid for: Open-Meteo's `current.time`, the start of the
    # 15-minute step the request fell in (12:00 for a request at 12:07). A model's valid time, not
    # an observation's; the name is kept because projects already map it.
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
    # What kind of place, as GeoNames codes it (geonames.org/export/codes.html): PPL a populated
    # place, PPLA the seat of a state or province, PRK a park, AIRP an airport...
    feature_code: str | None = None
