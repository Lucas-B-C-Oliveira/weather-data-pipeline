"""In-memory stand-ins for the ports, so tests never touch the network or a database."""

from collections.abc import Sequence
from uuid import UUID

from connector_sdk import UpstreamUnavailableError

from weather.models import City, CityFailure, Collection, CollectionRun, Page, WeatherReading


class InMemoryRepository:
    def __init__(self) -> None:
        self.runs: dict[UUID, CollectionRun] = {}
        self.readings: dict[tuple[str, object], WeatherReading] = {}
        self.healthy = True

    def save_run(self, run: CollectionRun, readings: Sequence[WeatherReading]) -> None:
        self.runs[run.id] = run
        for reading in readings:
            self.readings[(reading.city.name, reading.observed_at)] = reading

    def get_run(self, run_id: UUID) -> CollectionRun | None:
        return self.runs.get(run_id)

    def list_runs(self, *, limit: int, offset: int) -> Page[CollectionRun]:
        runs = sorted(self.runs.values(), key=lambda run: run.started_at, reverse=True)
        return Page(runs[offset : offset + limit], len(runs))

    def latest_readings(self, cities: Sequence[str] = ()) -> list[WeatherReading]:
        latest: dict[str, WeatherReading] = {}
        for reading in sorted(self.readings.values(), key=lambda r: r.observed_at):
            latest[reading.city.name] = reading
        return [r for name, r in sorted(latest.items()) if _matches(name, cities)]

    def list_readings(
        self, *, cities: Sequence[str] = (), limit: int, offset: int
    ) -> Page[WeatherReading]:
        readings = sorted(
            (r for r in self.readings.values() if _matches(r.city.name, cities)),
            key=lambda r: (r.observed_at, r.city.name),
            reverse=True,
        )
        return Page(readings[offset : offset + limit], len(readings))

    def known_cities(self) -> list[City]:
        return [reading.city for reading in self.latest_readings()]

    def ping(self) -> None:
        if not self.healthy:
            from psycopg import OperationalError  # noqa: PLC0415

            raise OperationalError("connection refused")


def _matches(name: str, cities: Sequence[str]) -> bool:
    return not cities or name.lower() in {city.strip().lower() for city in cities}


class FakeProvider:
    def __init__(self, readings: Sequence[WeatherReading] = (), *, down: bool = False) -> None:
        self._by_city = {reading.city.name: reading for reading in readings}
        self._down = down
        self.requested: list[City] = []

    def fetch_current(self, cities: Sequence[City]) -> Collection:
        self.requested = list(cities)
        if self._down:
            raise UpstreamUnavailableError("Open-Meteo answered 503")
        return Collection(
            readings=[self._by_city[c.name] for c in cities if c.name in self._by_city],
            failures=[
                CityFailure(c.name, "Invalid") for c in cities if c.name not in self._by_city
            ],
        )


class FakeGeocoder:
    def __init__(self, *places: City, down: bool = False) -> None:
        self._places = places
        self._down = down

    def search(self, name: str, limit: int) -> list[City]:
        if self._down:
            raise UpstreamUnavailableError("Could not reach the geocoder")
        return [p for p in self._places if p.name.casefold() == name.casefold()][:limit]
