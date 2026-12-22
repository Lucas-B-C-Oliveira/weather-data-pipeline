"""Collection: turn city names into coordinates, then fetch their current weather."""

from collections.abc import Callable, Iterable, Sequence

from connector_sdk import ConnectorError

from weather.collect.cities import DEFAULT_CITIES, CityDirectory
from weather.collect.connectors.base import Geocoder, WeatherProvider
from weather.models import City, CityFailure, Collection


class WeatherCollector:
    def __init__(
        self,
        provider: WeatherProvider,
        geocoder: Geocoder,
        known_cities: Callable[[], Iterable[City]] = tuple,
    ) -> None:
        """`known_cities` gives the cities collected before, besides the predefined ones."""
        self._provider = provider
        self._geocoder = geocoder
        self._known_cities = known_cities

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
        """Find each city's coordinates, reusing a known city whenever it is the same one.

        A name already known (predefined or collected before) needs no geocoding. A geocoded place
        that is a known city under another name, such as "Moskva", becomes that city.
        """
        directory = CityDirectory([*DEFAULT_CITIES, *self._known_cities()])
        cities: dict[str, City] = {}
        failures: list[CityFailure] = []
        for name in names:
            try:
                city = directory.find(name) or self._locate(name, directory)
            except ConnectorError as error:
                failures.append(CityFailure(name, str(error)))
                continue
            if city is None:
                failures.append(CityFailure(name, "City not found"))
                continue
            # Keyed by the resolved name, so "tokyo" and "Tokyo" are collected once.
            cities.setdefault(city.name, city)
        return list(cities.values()), failures

    def _locate(self, name: str, directory: CityDirectory) -> City | None:
        matches = self._geocoder.search(name, limit=1)
        return directory.same_place_as(matches[0]) if matches else None
