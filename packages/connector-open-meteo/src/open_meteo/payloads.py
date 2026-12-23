"""Open-Meteo's response contract. A missing field or a wrong type makes an answer unusable.

Strict: a number must come as a JSON number, not as text such as "12.5", and `current.time` as
the integer `timeformat=unixtime` asks for, so neither a string nor a time without a zone passes.
Lax validation would accept both. https://docs.pydantic.dev/latest/concepts/strict_mode/

Whether the values are plausible is not checked here: that is a decision for whoever uses them.
"""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    # In strict mode a float field still takes a JSON integer (60), never a string or a bool:
    # https://docs.pydantic.dev/latest/concepts/conversion_table/
    model_config = ConfigDict(strict=True)


class CurrentUnits(_Strict):
    temperature_2m: str
    relative_humidity_2m: Literal["%"]
    wind_speed_10m: str


class CurrentWeather(_Strict):
    # Seconds since 1970-01-01 00:00 UTC (`timeformat=unixtime`).
    time: int
    # "Current conditions are based on 15-minutely weather model data" (open-meteo.com/en/docs),
    # and `interval` is that step in seconds. Any other step breaks what `time` means here (the
    # start of a 15-minute step), so the answer is unusable.
    interval: Literal[900]
    temperature_2m: float
    relative_humidity_2m: float
    wind_speed_10m: float

    @property
    def valid_at(self) -> datetime:
        return datetime.fromtimestamp(self.time, UTC)


class ForecastPayload(_Strict):
    latitude: float
    longitude: float
    current_units: CurrentUnits
    current: CurrentWeather


class GeocodingMatch(_Strict):
    id: int
    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    country_code: str | None = None
    country: str | None = None
    admin1: str | None = None
    # GeoNames' feature code: PPL for a populated place, PRK for a park, AIRP for an airport...
    feature_code: str | None = None


class GeocodingPayload(_Strict):
    # The API leaves this field out when nothing matches.
    results: list[GeocodingMatch] = []
