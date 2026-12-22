"""Open-Meteo's response contract. A missing field or a wrong type makes an answer unusable.

Whether the values are plausible is not checked here: that is a decision for whoever uses them.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CurrentUnits(BaseModel):
    temperature_2m: str
    relative_humidity_2m: Literal["%"]
    wind_speed_10m: str


class CurrentWeather(BaseModel):
    time: datetime
    temperature_2m: float
    relative_humidity_2m: float
    wind_speed_10m: float


class ForecastPayload(BaseModel):
    latitude: float
    longitude: float
    current_units: CurrentUnits
    current: CurrentWeather


class GeocodingMatch(BaseModel):
    id: int
    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    country_code: str | None = None
    country: str | None = None
    admin1: str | None = None


class GeocodingPayload(BaseModel):
    # The API leaves this field out when nothing matches.
    results: list[GeocodingMatch] = []
