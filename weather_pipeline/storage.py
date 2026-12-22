"""Where results go: the CSV file and the SQLite history."""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

import pandas as pd

from weather_pipeline.models import WeatherReading

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS weather_readings (
    city             TEXT NOT NULL,
    observed_at      TEXT NOT NULL,
    temperature_c    REAL NOT NULL,
    humidity_percent REAL NOT NULL,
    wind_speed_ms    REAL NOT NULL,
    PRIMARY KEY (city, observed_at)
)
"""

# Idempotent: collecting the same observation twice updates it instead of duplicating it.
_UPSERT_READING = """
INSERT INTO weather_readings
    (city, observed_at, temperature_c, humidity_percent, wind_speed_ms)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT (city, observed_at) DO UPDATE SET
    temperature_c    = excluded.temperature_c,
    humidity_percent = excluded.humidity_percent,
    wind_speed_ms    = excluded.wind_speed_ms
"""

_SELECT_LATEST_PER_CITY = """
SELECT city, observed_at, temperature_c, humidity_percent, wind_speed_ms
FROM (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY city ORDER BY observed_at DESC) AS recency
    FROM weather_readings
)
WHERE recency = 1
ORDER BY city
"""


def export_csv(report: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(path, index=False)


class WeatherHistory:
    """Every reading ever collected."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def save(self, readings: Iterable[WeatherReading]) -> None:
        rows = [
            (
                reading.city,
                reading.observed_at.isoformat(),
                reading.temperature_c,
                reading.humidity_percent,
                reading.wind_speed_ms,
            )
            for reading in readings
        ]
        with self._connect() as connection:
            connection.executemany(_UPSERT_READING, rows)

    def latest(self) -> list[WeatherReading]:
        """Return the most recent reading of each city."""
        with self._connect() as connection:
            rows = connection.execute(_SELECT_LATEST_PER_CITY).fetchall()
        return [
            WeatherReading(city, datetime.fromisoformat(observed_at), *measurements)
            for city, observed_at, *measurements in rows
        ]

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection that commits on success, rolls back on error and always closes."""
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._database_path)) as connection, connection:
            connection.execute(_CREATE_TABLE)
            yield connection
