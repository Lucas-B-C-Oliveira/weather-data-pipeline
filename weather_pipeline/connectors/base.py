"""Contracts a data source must fulfil. The rest of the pipeline depends only on these."""

from collections.abc import Sequence
from typing import Protocol

from weather_pipeline.models import City, WeatherReading


class WeatherConnector(Protocol):
    def fetch_current(self, cities: Sequence[City]) -> list[WeatherReading]:
        """Return the current weather, leaving out cities whose data is invalid."""
        ...


class Geocoder(Protocol):
    def locate(self, city_name: str) -> City:
        """Return the city's coordinates or raise `CityNotFoundError`."""
        ...
