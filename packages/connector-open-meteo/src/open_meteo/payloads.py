"""Open-Meteo's response contract. A missing field or a wrong type makes an answer unusable.

Strict: a number must come as a JSON number, not as text such as "12.5", and `current.time` as
the integer `timeformat=unixtime` asks for, so neither a string nor a time without a zone passes.
Lax validation would accept both. https://docs.pydantic.dev/latest/concepts/strict_mode/

Whether the values are plausible is not checked here: that is a decision for whoever uses them.
"""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidatorFunctionWrapHandler,
    field_validator,
)

MAX_UNIX_SECONDS = int(datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC).timestamp())
# More people than live on Earth, with room: anything above is not a place's population.
MAX_POPULATION = 10**10


class _Strict(BaseModel):
    # In strict mode a float field still takes a JSON integer (60), never a string or a bool:
    # https://docs.pydantic.dev/latest/concepts/conversion_table/. Strict mode still lets NaN and
    # infinity through (`allow_inf_nan` "Defaults to True"), and Python's JSON parser reads the
    # literals `NaN` and `Infinity`: neither is a temperature.
    model_config = ConfigDict(strict=True, allow_inf_nan=False)


class CurrentUnits(_Strict):
    temperature_2m: str
    relative_humidity_2m: Literal["%"]
    wind_speed_10m: str


class CurrentWeather(_Strict):
    # Seconds since 1970-01-01 00:00 UTC (`timeformat=unixtime`), within what a datetime holds
    # (up to 9999-12-31 23:59:59 UTC): past it, converting would raise instead of refusing.
    time: int = Field(ge=0, le=MAX_UNIX_SECONDS)
    # "Current conditions are based on 15-minutely weather model data" (open-meteo.com/en/docs),
    # and `interval` is that step in seconds, looking back from `time`: "an interval of 900
    # seconds (15 minutes) means that aggregated metrics such as precipitation reflect the total"
    # of the 15 minutes before it. Any other step is not the 15-minute data this connector reads,
    # so the answer is unusable.
    interval: Literal[900]
    temperature_2m: float
    relative_humidity_2m: float
    wind_speed_10m: float

    @property
    def valid_at(self) -> datetime:
        return datetime.fromtimestamp(self.time, UTC)


class ForecastPayload(_Strict):
    # WGS84 degrees, as geocoding's: a point outside them is no place, and a project computing a
    # distance from it would break, not just be wrong.
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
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
    # "Number of inhabitants" (/en/docs/geocoding-api); left out when unknown ("Empty fields are
    # not returned"). A value no place has (negative, or past `MAX_POPULATION`, such as a
    # 310-digit number) reads as unknown: one odd value must not lose the search.
    population: int | None = None

    @field_validator("population", mode="wrap")
    @classmethod
    def _population_or_unknown(cls, value: Any, handler: ValidatorFunctionWrapHandler) -> Any:
        try:
            population = handler(value)
        except ValidationError:
            return None
        if population is None or not 0 <= population <= MAX_POPULATION:
            return None
        return population


class GeocodingPayload(_Strict):
    # The API leaves this field out when nothing matches.
    results: list[GeocodingMatch] = []
