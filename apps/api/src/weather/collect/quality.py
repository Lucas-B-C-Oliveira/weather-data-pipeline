"""Data quality: what makes a reading suspect. Suspect readings are kept and flagged, never dropped.

A source can be wrong in ways a schema cannot see: a value no weather station has ever recorded, an
old answer served as current, data for another place. Each check below adds a human-readable issue
to the reading; the API and the web app show them, and every consumer decides what to do.
"""

from datetime import datetime, timedelta

from weather.collect.cities import distance_km
from weather.models import MAX_CLOCK_SKEW, City

# Records on Earth: -89.2 °C (Vostok, 1983) and 56.7 °C (Death Valley, 1913).
PLAUSIBLE_TEMPERATURE_C = (-90.0, 60.0)
PLAUSIBLE_HUMIDITY_PERCENT = (0.0, 100.0)
# The strongest recorded surface gust is 113 m/s.
PLAUSIBLE_WIND_SPEED_MPS = (0.0, 120.0)

# Sources answer for the centre of a grid cell, a few kilometres off. Further, it is another place.
MAX_LOCATION_DRIFT_KM = 50
# Open-Meteo's "current" conditions are weather-model values: 15-minutely model data in Central
# Europe and North America, hourly data interpolated elsewhere; `current.time` is "the moment at
# which the data is valid", and `interval` looks backwards: sums and averages are "the total from
# the previous 15 minutes" (open-meteo.com/en/docs). Observed, not documented: `time` is the
# latest 15-minute step at or before the request (asked at 01:59, it says 01:45). So a current
# answer is under 15 minutes old. One valid 3 hours before collection is not current: a cache or
# the source served an old answer. Models are themselves re-run only every 1 to 6 hours
# (open-meteo.com/en/features), so 3 hours stays clear of that.
MAX_READING_AGE = timedelta(hours=3)


def find_issues(  # noqa: PLR0913 - one argument per fact being checked
    *,
    temperature_c: float,
    humidity_percent: float,
    wind_speed_mps: float,
    observed_at: datetime,
    requested: City,
    answered_for: City,
    now: datetime,
) -> list[str]:
    """Every reason to doubt a reading; empty when it looks right."""
    issues = [
        *_out_of_range("Temperature", temperature_c, "°C", PLAUSIBLE_TEMPERATURE_C),
        *_out_of_range("Humidity", humidity_percent, "%", PLAUSIBLE_HUMIDITY_PERCENT),
        *_out_of_range("Wind speed", wind_speed_mps, "m/s", PLAUSIBLE_WIND_SPEED_MPS),
    ]
    if observed_at < now - MAX_READING_AGE:
        issues.append(f"Valid at {observed_at:%Y-%m-%d %H:%M} UTC: older than 3 hours")
    elif observed_at > now + MAX_CLOCK_SKEW:
        issues.append(f"Valid at {observed_at:%Y-%m-%d %H:%M} UTC: in the future")
    drift = distance_km(requested, answered_for)
    if drift > MAX_LOCATION_DRIFT_KM:
        issues.append(f"Data is for a point {drift:.0f} km away from the city")
    return issues


def _out_of_range(name: str, value: float, unit: str, bounds: tuple[float, float]) -> list[str]:
    low, high = bounds
    if low <= value <= high:
        return []
    return [f"{name} {value:g} {unit} is outside the plausible range ({low:g} to {high:g} {unit})"]
