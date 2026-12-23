"""The report as the exercise's CSV, and as a text table for the terminal."""

from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC

import pandas as pd

from weather.process.report import ReportRow, TemperatureUnit, Units, WindSpeedUnit

CSV_FILENAME = "weather_data.csv"

# Exactly the columns and headers of the exercise's example output, in its order, then the time
# each row's values are valid for: cities collected at different times must not read as one
# moment. "Valid", not "observed": Open-Meteo's current conditions are weather-model values.
CSV_HEADERS = {
    "city": "City",
    "temperature_celsius": "Temperature (C)",
    "temperature_fahrenheit": "Temperature (F)",
    "humidity_percent": "Humidity (%)",
    "wind_speed_mps": "Wind Speed (m/s)",
    "wind_speed_mph": "Wind Speed (mph)",
    "observed_at": "Valid At (UTC)",
}


# The columns each unit choice leaves out. `both`, the default, keeps every column.
_DROPPED_FOR = {
    TemperatureUnit.CELSIUS: ["Temperature (F)"],
    TemperatureUnit.FAHRENHEIT: ["Temperature (C)"],
    TemperatureUnit.BOTH: [],
    WindSpeedUnit.MS: ["Wind Speed (mph)"],
    WindSpeedUnit.MPH: ["Wind Speed (m/s)"],
    WindSpeedUnit.BOTH: [],
}


def to_csv(rows: Sequence[ReportRow], units: Units = Units()) -> str:  # noqa: B008 - frozen
    """The rows, in their order, with the exercise's columns and headers.

    Asking for one unit drops the other's column; by default every column is kept.
    """
    dropped = _DROPPED_FOR[units.temperature] + _DROPPED_FOR[units.wind_speed]
    return _exercise_table(rows).drop(columns=dropped).to_csv(index=False)


def to_text_table(rows: Sequence[ReportRow]) -> str:
    """The same table, aligned for a terminal."""
    return _exercise_table(rows).to_string(index=False)


def _exercise_table(rows: Sequence[ReportRow]) -> pd.DataFrame:
    table = pd.DataFrame([asdict(row) for row in rows], columns=list(CSV_HEADERS))
    # The city as every view names it: with its region and country whenever the name alone does
    # not say which city it is (`weather.models.CityNames`), so no row is ambiguous.
    table["city"] = [row.display_name for row in rows]
    table["observed_at"] = [f"{row.observed_at.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}" for row in rows]
    return table.rename(columns=CSV_HEADERS)
