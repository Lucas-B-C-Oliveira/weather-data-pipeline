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

# Measurements written with one decimal (humidity is written as a whole percent).
DECIMAL_COLUMNS = [
    "temperature_celsius",
    "temperature_fahrenheit",
    "wind_speed_mps",
    "wind_speed_mph",
]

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
    """The rows, in their order, with the exercise's columns and headers, each line ending in
    "\n" whatever the system.

    Asking for one unit drops the other's column; by default every column is kept.
    """
    dropped = _DROPPED_FOR[units.temperature] + _DROPPED_FOR[units.wind_speed]
    # "\n" on every system: pandas' default is `os.linesep`, so Windows would get "\r\n", and a
    # file written in text mode there would turn it into "\r\r\n" (pandas.pydata.org/docs/
    # reference/api/pandas.DataFrame.to_csv.html). Write the result as bytes, untranslated.
    table = _exercise_table(rows).drop(columns=dropped)
    return table.to_csv(index=False, lineterminator="\n")


def to_text_table(rows: Sequence[ReportRow]) -> str:
    """The same table, aligned for a terminal."""
    return _exercise_table(rows).to_string(index=False)


def _exercise_table(rows: Sequence[ReportRow]) -> pd.DataFrame:
    table = pd.DataFrame([asdict(row) for row in rows], columns=list(CSV_HEADERS))
    # The city as every view names it: with its region and country whenever the name alone does
    # not say which city it is (`weather.models.CityNames`), so no row is ambiguous.
    table["city"] = [row.display_name for row in rows]
    table["observed_at"] = [f"{row.observed_at.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}" for row in rows]
    # One precision for every measurement: one decimal, and humidity, a whole percent, as an
    # integer. The values themselves are kept as Open-Meteo sent them everywhere else.
    for column in DECIMAL_COLUMNS:
        table[column] = table[column].astype(float).round(1)
    table["humidity_percent"] = table["humidity_percent"].astype(float).round().astype("int64")
    return table.rename(columns=CSV_HEADERS)
