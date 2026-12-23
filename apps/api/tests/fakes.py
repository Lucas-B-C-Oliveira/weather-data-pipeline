"""In-memory stand-ins for the ports, so tests never touch the network or a database."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from uuid import UUID

from connector_sdk import UpstreamUnavailableError

from weather.errors import DatabaseUnavailableError
from weather.models import City, CityFailure, Collection, CollectionRun, Page, WeatherReading


class InMemoryRepository:
    def __init__(self) -> None:
        self.runs: dict[UUID, CollectionRun] = {}
        self.readings: dict[tuple[str, object], WeatherReading] = {}
        self.healthy = True

    def save_run(
        self,
        run: CollectionRun,
        readings: Sequence[WeatherReading],
        supersedes: Mapping[str, str] | None = None,
    ) -> None:
        self.runs[run.id] = run
        for new, old in (supersedes or {}).items():
            for key, reading in list(self.readings.items()):
                if reading.city.id == old:
                    del self.readings[key]
                    moved = replace(reading, city=replace(reading.city, id=new))
                    self.readings[(new, reading.observed_at)] = moved
        for reading in readings:
            self.readings[(reading.city.id, reading.observed_at)] = reading

    def get_run(self, run_id: UUID) -> CollectionRun | None:
        return self.runs.get(run_id)

    def list_runs(self, *, limit: int, offset: int) -> Page[CollectionRun]:
        runs = sorted(self.runs.values(), key=lambda run: run.started_at, reverse=True)
        return Page(runs[offset : offset + limit], len(runs))

    def latest_readings(
        self, cities: Sequence[str] = (), city_ids: Sequence[str] = ()
    ) -> list[WeatherReading]:
        latest: dict[str, WeatherReading] = {}
        for reading in sorted(self.readings.values(), key=lambda r: r.observed_at):
            latest[reading.city.id] = reading
        return [r for _, r in sorted(latest.items()) if _matches(r.city, cities, city_ids)]

    def list_readings(
        self,
        *,
        cities: Sequence[str] = (),
        city_ids: Sequence[str] = (),
        limit: int,
        offset: int,
    ) -> Page[WeatherReading]:
        readings = sorted(
            (r for r in self.readings.values() if _matches(r.city, cities, city_ids)),
            key=lambda r: (r.observed_at, r.city.name),
            reverse=True,
        )
        return Page(readings[offset : offset + limit], len(readings))

    def known_cities(self) -> list[City]:
        return [reading.city for reading in self.latest_readings()]

    def ping(self) -> None:
        if not self.healthy:
            raise DatabaseUnavailableError("connection refused")


def _matches(city: City, names: Sequence[str], ids: Sequence[str]) -> bool:
    if not names and not ids:
        return True
    return city.name.lower() in {name.strip().lower() for name in names} or city.id in ids


class FakeProvider:
    def __init__(self, readings: Sequence[WeatherReading] = (), *, down: bool = False) -> None:
        self._by_city = {reading.city.id: reading for reading in readings}
        self._down = down
        self.requested: list[City] = []

    def fetch_current(self, cities: Sequence[City]) -> Collection:
        self.requested = list(cities)
        if self._down:
            raise UpstreamUnavailableError("Open-Meteo answered 503")
        return Collection(
            readings=[self._by_city[c.id] for c in cities if c.id in self._by_city],
            failures=[CityFailure(c.label, "Invalid") for c in cities if c.id not in self._by_city],
        )


class FakeGeocoder:
    def __init__(self, *places: City, down: bool = False) -> None:
        self._places = places
        self._down = down
        self.searches = 0

    def search(self, name: str, limit: int, country_code: str | None = None) -> list[City]:
        self.searches += 1
        if self._down:
            raise UpstreamUnavailableError("Could not reach the geocoder")
        return [
            place
            for place in self._places
            if place.name.casefold() == name.casefold()
            and (country_code is None or place.country_code == country_code)
        ][:limit]
