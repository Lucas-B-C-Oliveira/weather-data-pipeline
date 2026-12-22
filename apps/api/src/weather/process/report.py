"""2. Process: the report, its unit conversions and the ranking.

pandas does the work, but it never leaves this module: callers get `ReportRow`s, plain typed rows.
Replacing pandas means rewriting this file and nothing else.
"""

from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import datetime
from enum import StrEnum
from typing import Any

import pandas as pd

from weather.models import WeatherReading

MPH_PER_MPS = 2.236936

# Both conversions work on one number or on a whole pandas column at once.


def celsius_to_fahrenheit[N: (float, "pd.Series[float]")](celsius: N) -> N:
    return celsius * 9 / 5 + 32


def mps_to_mph[N: (float, "pd.Series[float]")](meters_per_second: N) -> N:
    return meters_per_second * MPH_PER_MPS


class Metric(StrEnum):
    """What cities can be ranked and charted by."""

    TEMPERATURE = "temperature"
    HUMIDITY = "humidity"
    WIND_SPEED = "wind_speed"

    @property
    def field(self) -> str:
        """The `ReportRow` field holding this metric, in metric units."""
        return _METRIC_FIELDS[self]

    @property
    def label(self) -> str:
        return _METRIC_LABELS[self]


class TemperatureUnit(StrEnum):
    """Which temperature columns to show. Named as Open-Meteo names them."""

    CELSIUS = "celsius"
    FAHRENHEIT = "fahrenheit"
    BOTH = "both"


class WindSpeedUnit(StrEnum):
    """Which wind speed columns to show: m/s (`ms`, Open-Meteo's name), mph or both."""

    MS = "ms"
    MPH = "mph"
    BOTH = "both"


@dataclass(frozen=True, slots=True)
class Units:
    """The units a representation shows. `both` keeps every column; where a single value fits (a
    chart bar), it means the metric unit."""

    temperature: TemperatureUnit = TemperatureUnit.BOTH
    wind_speed: WindSpeedUnit = WindSpeedUnit.BOTH


_METRIC_FIELDS = {
    Metric.TEMPERATURE: "temperature_celsius",
    Metric.HUMIDITY: "humidity_percent",
    Metric.WIND_SPEED: "wind_speed_mps",
}

_METRIC_LABELS = {
    Metric.TEMPERATURE: "Temperature (C)",
    Metric.HUMIDITY: "Humidity (%)",
    Metric.WIND_SPEED: "Wind Speed (m/s)",
}


@dataclass(frozen=True, slots=True)
class ReportRow:
    """One city in the report: metric values, their imperial conversions and its position."""

    city: str
    country_code: str | None
    latitude: float
    longitude: float
    observed_at: datetime
    temperature_celsius: float
    temperature_fahrenheit: float
    humidity_percent: float
    wind_speed_mps: float
    wind_speed_mph: float
    issues: tuple[str, ...]
    rank: int | None = None

    def value(self, metric: Metric) -> float:
        value: float = getattr(self, metric.field)
        return value

    def value_in(self, metric: Metric, units: Units) -> float:
        """The metric in the unit asked for; `both` gives the metric unit."""
        if metric is Metric.TEMPERATURE and units.temperature is TemperatureUnit.FAHRENHEIT:
            return self.temperature_fahrenheit
        if metric is Metric.WIND_SPEED and units.wind_speed is WindSpeedUnit.MPH:
            return self.wind_speed_mph
        return self.value(metric)


def metric_label(metric: Metric, units: Units) -> str:
    """The metric's name and unit, such as `Temperature (F)` when Fahrenheit is asked for."""
    if metric is Metric.TEMPERATURE and units.temperature is TemperatureUnit.FAHRENHEIT:
        return "Temperature (F)"
    if metric is Metric.WIND_SPEED and units.wind_speed is WindSpeedUnit.MPH:
        return "Wind Speed (mph)"
    return metric.label


def build_report(readings: Sequence[WeatherReading]) -> list[ReportRow]:
    """One row per reading, in the given order, with °F and mph calculated from °C and m/s."""
    return _to_rows(_frame(readings))


def rank_cities(
    readings: Sequence[WeatherReading],
    metric: Metric,
    *,
    ascending: bool = False,
    limit: int | None = None,
) -> list[ReportRow]:
    """Sort cities by a metric (highest first by default), keep the top `limit`, number from 1.

    Ties are broken by city name, so the order is the same on every call.
    """
    ranked = _frame(readings).sort_values(
        [metric.field, "city"], ascending=[ascending, True], ignore_index=True
    )
    if limit is not None:
        ranked = ranked.head(limit)
    ranked["rank"] = range(1, len(ranked) + 1)
    return _to_rows(ranked)


def _frame(readings: Sequence[WeatherReading]) -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            "city": [r.city.name for r in readings],
            "country_code": [r.city.country_code for r in readings],
            "latitude": [r.city.latitude for r in readings],
            "longitude": [r.city.longitude for r in readings],
            "observed_at": [r.observed_at for r in readings],
            "temperature_celsius": [r.temperature_c for r in readings],
            "humidity_percent": [r.humidity_percent for r in readings],
            "wind_speed_mps": [r.wind_speed_mps for r in readings],
            "issues": [r.issues for r in readings],
        }
    )
    # Open-Meteo can send -0.0, which would print as "-0.0". Adding 0.0 turns it into 0.0.
    measurements = ["temperature_celsius", "humidity_percent", "wind_speed_mps"]
    frame[measurements] = frame[measurements].astype(float) + 0.0
    frame["temperature_fahrenheit"] = celsius_to_fahrenheit(frame["temperature_celsius"]).round(1)
    frame["wind_speed_mph"] = mps_to_mph(frame["wind_speed_mps"]).round(1)
    return frame


def _to_rows(frame: pd.DataFrame) -> list[ReportRow]:
    names = [field.name for field in fields(ReportRow) if field.name in frame.columns]
    return [
        ReportRow(**{name: _plain(record[name]) for name in names})
        for record in frame.to_dict("records")
    ]


def _plain(value: object) -> Any:
    """numpy scalars and pandas timestamps become plain Python values."""
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    item = getattr(value, "item", None)
    return item() if callable(item) else value
