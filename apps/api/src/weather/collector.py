"""Collection: turn city names into coordinates, then fetch their current weather."""

from collections.abc import Sequence

from weather.cities import DEFAULT_CITIES, find_default_city
from weather.connectors.base import Geocoder, WeatherProvider
from weather.errors import ConnectorError
from weather.models import City, CityFailure, Collection


class WeatherCollector:
    def __init__(self, provider: WeatherProvider, geocoder: Geocoder) -> None:
        self._provider = provider
        self._geocoder = geocoder

    def collect(self, city_names: Sequence[str] = ()) -> Collection:
        """Collect the named cities, or the predefined ones when no name is given.

        Never raises for a bad city or an unavailable API: every problem becomes a failure, so the
        caller always gets a complete account of what happened.
        """
        cities, failures = self._resolve(city_names) if city_names else (list(DEFAULT_CITIES), [])
        if not cities:
            return Collection(failures=failures)

        try:
            collection = self._provider.fetch_current(cities)
        except ConnectorError as error:
            return Collection(
                failures=[*failures, *(CityFailure(c.name, str(error)) for c in cities)]
            )
        return Collection(collection.readings, [*failures, *collection.failures])

    def _resolve(self, names: Sequence[str]) -> tuple[list[City], list[CityFailure]]:
        """Find each city's coordinates: predefined cities first, the geocoder for the others."""
        cities: dict[str, City] = {}
        failures: list[CityFailure] = []
        for name in names:
            try:
                city = find_default_city(name) or self._locate(name)
            except ConnectorError as error:
                failures.append(CityFailure(name, str(error)))
                continue
            if city is None:
                failures.append(CityFailure(name, "City not found"))
                continue
            # Keyed by the resolved name, so "tokyo" and "Tokyo" are collected once.
            cities.setdefault(city.name, city)
        return list(cities.values()), failures

    def _locate(self, name: str) -> City | None:
        matches = self._geocoder.search(name, limit=1)
        return matches[0] if matches else None
