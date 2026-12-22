"""Pandas transformations: unit conversion and ranking."""

from collections.abc import Sequence
from dataclasses import asdict
from enum import StrEnum

import pandas as pd

from weather_pipeline.models import WeatherReading

MPH_PER_METER_PER_SECOND = 2.236936

CITY = "City"
TEMPERATURE_C = "Temperature (C)"
TEMPERATURE_F = "Temperature (F)"
HUMIDITY = "Humidity (%)"
WIND_SPEED_MS = "Wind Speed (m/s)"
WIND_SPEED_MPH = "Wind Speed (mph)"

REPORT_COLUMNS = [CITY, TEMPERATURE_C, TEMPERATURE_F, HUMIDITY, WIND_SPEED_MS, WIND_SPEED_MPH]


class Metric(StrEnum):
    """What cities can be ranked and charted by."""

    TEMPERATURE = "temperature"
    HUMIDITY = "humidity"
    WIND = "wind"

    @property
    def column(self) -> str:
        return _METRIC_COLUMNS[self]


_METRIC_COLUMNS = {
    Metric.TEMPERATURE: TEMPERATURE_C,
    Metric.HUMIDITY: HUMIDITY,
    Metric.WIND: WIND_SPEED_MS,
}


def build_report(readings: Sequence[WeatherReading]) -> pd.DataFrame:
    """Build the report table, adding the Fahrenheit and mph columns."""
    report = pd.DataFrame([asdict(reading) for reading in readings]).rename(
        columns={
            "city": CITY,
            "temperature_c": TEMPERATURE_C,
            "humidity_percent": HUMIDITY,
            "wind_speed_ms": WIND_SPEED_MS,
        }
    )
    # The API can send -0.0, which would be exported as "-0.0". Adding 0.0 turns it into 0.0.
    measurements = [TEMPERATURE_C, HUMIDITY, WIND_SPEED_MS]
    report[measurements] = report[measurements] + 0.0
    report[TEMPERATURE_F] = (report[TEMPERATURE_C] * 9 / 5 + 32).round(1)
    report[WIND_SPEED_MPH] = (report[WIND_SPEED_MS] * MPH_PER_METER_PER_SECOND).round(1)
    return report[REPORT_COLUMNS]


def rank_cities(
    report: pd.DataFrame,
    metric: Metric,
    *,
    ascending: bool = False,
    top: int | None = None,
) -> pd.DataFrame:
    """Sort cities by a metric, highest first by default, keeping only the `top` ones if given."""
    ranked = report.sort_values(metric.column, ascending=ascending, ignore_index=True)
    return ranked if top is None else ranked.head(top)
