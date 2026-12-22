"""Data processing with pandas: the report table, unit conversions, ranking and CSV export."""

from collections.abc import Sequence
from enum import StrEnum

import pandas as pd

from weather.models import WeatherReading

MPH_PER_MPS = 2.236936

REPORT_COLUMNS = [
    "city",
    "country_code",
    "latitude",
    "longitude",
    "observed_at",
    "temperature_celsius",
    "temperature_fahrenheit",
    "humidity_percent",
    "wind_speed_mps",
    "wind_speed_mph",
]

# The CSV keeps exactly the columns and headers of the exercise's example output.
CSV_HEADERS = {
    "city": "City",
    "temperature_celsius": "Temperature (C)",
    "temperature_fahrenheit": "Temperature (F)",
    "humidity_percent": "Humidity (%)",
    "wind_speed_mps": "Wind Speed (m/s)",
    "wind_speed_mph": "Wind Speed (mph)",
}


class Metric(StrEnum):
    """What cities can be ranked and charted by."""

    TEMPERATURE = "temperature"
    HUMIDITY = "humidity"
    WIND_SPEED = "wind_speed"

    @property
    def column(self) -> str:
        return _METRIC_COLUMNS[self]

    @property
    def label(self) -> str:
        return CSV_HEADERS[self.column]


_METRIC_COLUMNS = {
    Metric.TEMPERATURE: "temperature_celsius",
    Metric.HUMIDITY: "humidity_percent",
    Metric.WIND_SPEED: "wind_speed_mps",
}


def build_report(readings: Sequence[WeatherReading]) -> pd.DataFrame:
    """One row per reading, with the Fahrenheit and mph columns calculated from metric units."""
    report = pd.DataFrame(
        [
            {
                "city": reading.city.name,
                "country_code": reading.city.country_code,
                "latitude": reading.city.latitude,
                "longitude": reading.city.longitude,
                "observed_at": reading.observed_at,
                "temperature_celsius": reading.temperature_c,
                "humidity_percent": reading.humidity_percent,
                "wind_speed_mps": reading.wind_speed_mps,
            }
            for reading in readings
        ],
        columns=[
            column for column in REPORT_COLUMNS if not column.endswith(("_fahrenheit", "_mph"))
        ],
    )
    # Open-Meteo can send -0.0, which would print as "-0.0". Adding 0.0 turns it into 0.0.
    measurements = ["temperature_celsius", "humidity_percent", "wind_speed_mps"]
    report[measurements] = report[measurements].astype(float) + 0.0
    report["temperature_fahrenheit"] = (report["temperature_celsius"] * 9 / 5 + 32).round(1)
    report["wind_speed_mph"] = (report["wind_speed_mps"] * MPH_PER_MPS).round(1)
    return report[REPORT_COLUMNS]


def rank_cities(
    report: pd.DataFrame,
    metric: Metric,
    *,
    ascending: bool = False,
    limit: int | None = None,
) -> pd.DataFrame:
    """Sort cities by a metric (highest first by default) and number them from 1.

    Ties are broken by city name, so the order is the same on every call.
    """
    ranked = report.sort_values(
        [metric.column, "city"], ascending=[ascending, True], ignore_index=True
    )
    if limit is not None:
        ranked = ranked.head(limit)
    ranked.insert(0, "rank", range(1, len(ranked) + 1))
    return ranked


def to_csv(report: pd.DataFrame) -> str:
    """The report in the exercise's CSV format."""
    return report[list(CSV_HEADERS)].rename(columns=CSV_HEADERS).to_csv(index=False)
