"""The ports the collector depends on. Adapters (see `adapters/`) implement them over a connector.

A new data source = a connector package plus one adapter here; nothing else changes.
"""

from collections.abc import Sequence
from typing import Protocol

from weather.models import City, Collection


class WeatherProvider(Protocol):
    def fetch_current(self, cities: Sequence[City]) -> Collection:
        """Return the current weather of each city, reporting invalid cities as failures.

        Raises `ConnectorError` when the provider cannot be used at all.
        """
        ...


class Geocoder(Protocol):
    def search(self, name: str, limit: int) -> list[City]:
        """Return up to `limit` places matching the name, best match first.

        Raises `ConnectorError` when the geocoding service cannot be used.
        """
        ...
