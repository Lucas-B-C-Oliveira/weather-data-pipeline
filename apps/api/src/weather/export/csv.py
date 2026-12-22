"""The report as `weather_data.csv`, in the exact format of the exercise's example output."""

import pandas as pd

CSV_FILENAME = "weather_data.csv"

# The CSV keeps exactly the columns and headers of the exercise's example output.
CSV_HEADERS = {
    "city": "City",
    "temperature_celsius": "Temperature (C)",
    "temperature_fahrenheit": "Temperature (F)",
    "humidity_percent": "Humidity (%)",
    "wind_speed_mps": "Wind Speed (m/s)",
    "wind_speed_mph": "Wind Speed (mph)",
}


def to_csv(report: pd.DataFrame) -> str:
    """The report's rows, in their current order, with the exercise's columns and headers."""
    return report[list(CSV_HEADERS)].rename(columns=CSV_HEADERS).to_csv(index=False)
