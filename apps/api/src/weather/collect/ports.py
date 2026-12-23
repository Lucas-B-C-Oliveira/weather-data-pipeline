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
    def search(
        self,
        name: str,
        limit: int,
        country_code: str | None = None,
        *,
        qualifier: str | None = None,
    ) -> list[City]:
        """Return up to `limit` populated places matching the name, in the service's own order
        (Open-Meteo's first result first), only in the country given (ISO 3166-1 alpha-2) and
        the region or country `qualifier` names ("Vermont", "VT", "United States").

        Raises `ConnectorError` when the geocoding service cannot be used.
        """
        ...
