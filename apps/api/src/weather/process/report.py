"""2. Process: the report, its unit conversions and the ranking.

pandas does the work here, and callers get `ReportRow`s, plain typed rows. The only other module
that uses pandas is `export/csv.py`, which writes the exercise's CSV from a DataFrame.
"""

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import datetime
from enum import StrEnum
from typing import Any

import pandas as pd

from weather.models import WeatherReading

MPH_PER_MPS = 2.236936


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

    city_id: str
    city: str
    country_code: str | None
    country: str | None
    region: str | None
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


def display_names(rows: Sequence[ReportRow]) -> list[str]:
    """Each row's city name, with its region and country when another row has the same name:
    "Springfield (Missouri, US)" next to "Springfield (Illinois, US)", but plain "Tokyo"."""
    counts = Counter(row.city.casefold() for row in rows)
    return [
        f"{row.city} ({_qualifier(row)})" if counts[row.city.casefold()] > 1 else row.city
        for row in rows
    ]


def _qualifier(row: ReportRow) -> str:
    parts = [part for part in (row.region, row.country_code) if part]
    return ", ".join(parts) or row.city_id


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

    Ties are broken by city name, then id, so the order is the same on every call.
    """
    ranked = _frame(readings).sort_values(
        [metric.field, "city", "city_id"], ascending=[ascending, True, True], ignore_index=True
    )
    if limit is not None:
        ranked = ranked.head(limit)
    ranked["rank"] = range(1, len(ranked) + 1)
    return _to_rows(ranked)


def _frame(readings: Sequence[WeatherReading]) -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            "city_id": [r.city.id for r in readings],
            "city": [r.city.name for r in readings],
            "country_code": [r.city.country_code for r in readings],
            "country": [r.city.country for r in readings],
            "region": [r.city.region for r in readings],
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
    """numpy scalars and pandas timestamps become plain Python values, and a missing text (which
    pandas' string columns hold as NaN) becomes None again."""
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, float) and math.isnan(value):
        return None
    item = getattr(value, "item", None)
    return item() if callable(item) else value
