"""The report as the exercise's CSV, and as a text table for the terminal."""

from collections.abc import Sequence
from dataclasses import asdict

import pandas as pd

from weather.process.report import ReportRow

CSV_FILENAME = "weather_data.csv"

# Exactly the columns and headers of the exercise's example output.
CSV_HEADERS = {
    "city": "City",
    "temperature_celsius": "Temperature (C)",
    "temperature_fahrenheit": "Temperature (F)",
    "humidity_percent": "Humidity (%)",
    "wind_speed_mps": "Wind Speed (m/s)",
    "wind_speed_mph": "Wind Speed (mph)",
}


def to_csv(rows: Sequence[ReportRow]) -> str:
    """The rows, in their order, with the exercise's columns and headers."""
    return _exercise_table(rows).to_csv(index=False)


def to_text_table(rows: Sequence[ReportRow]) -> str:
    """The same table, aligned for a terminal."""
    return _exercise_table(rows).to_string(index=False)


def _exercise_table(rows: Sequence[ReportRow]) -> pd.DataFrame:
    table = pd.DataFrame([asdict(row) for row in rows], columns=list(CSV_HEADERS))
    return table.rename(columns=CSV_HEADERS)
