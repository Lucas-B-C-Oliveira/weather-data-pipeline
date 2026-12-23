"""In-memory stand-ins for the ports, so tests never touch the network or a database."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from connector_sdk import ConnectorError, UpstreamUnavailableError

from weather.collect.cities import US_STATES, normalize
from weather.errors import DatabaseUnavailableError
from weather.models import City, CityFailure, Collection, CollectionRun, Page, WeatherReading
from weather.storage.repository import END_OF_TIME


class InMemoryRepository:
    """Behaves like `PostgresWeatherRepository`, down to `DatabaseUnavailableError` from every
    method while `healthy` is false."""

    def __init__(self) -> None:
        self.runs: dict[UUID, CollectionRun] = {}
        self.readings: dict[tuple[str, object], WeatherReading] = {}
        # Once a city's name alone found it, it keeps that (as the SQL upsert does).
        self.found_by_name: set[str] = set()
        self.healthy = True

    def _reachable(self) -> None:
        if not self.healthy:
            raise DatabaseUnavailableError("connection refused")

    def save_run(
        self,
        run: CollectionRun,
        readings: Sequence[WeatherReading],
        supersedes: Mapping[str, str] | None = None,
    ) -> None:
        self._reachable()
        self.runs[run.id] = run
        self.found_by_name |= {r.city.id for r in readings if r.city.resolves_by_name}
        for new, old in (supersedes or {}).items():
            for key, reading in list(self.readings.items()):
                if reading.city.id == old:
                    del self.readings[key]
                    moved = replace(reading, city=replace(reading.city, id=new))
                    self.readings.setdefault((new, reading.observed_at), moved)
        for reading in readings:
            self.readings[(reading.city.id, reading.observed_at)] = reading
        for key, reading in self.readings.items():
            found = reading.city.id in self.found_by_name
            self.readings[key] = replace(
                reading, city=replace(reading.city, resolves_by_name=found)
            )

    def get_run(self, run_id: UUID) -> CollectionRun | None:
        self._reachable()
        return self.runs.get(run_id)

    def list_runs(self, *, limit: int, offset: int) -> Page[CollectionRun]:
        self._reachable()
        runs = sorted(self.runs.values(), key=lambda run: run.started_at, reverse=True)
        return Page(runs[offset : offset + limit], len(runs))

    def latest_readings(
        self,
        cities: Sequence[str] = (),
        city_ids: Sequence[str] = (),
        *,
        not_after: datetime = END_OF_TIME,
    ) -> list[WeatherReading]:
        self._reachable()
        latest: dict[str, WeatherReading] = {}
        for reading in sorted(self.readings.values(), key=lambda r: r.observed_at):
            if reading.observed_at <= not_after:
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
        self._reachable()
        readings = sorted(
            (r for r in self.readings.values() if _matches(r.city, cities, city_ids)),
            key=lambda r: (r.observed_at, r.city.name),
            reverse=True,
        )
        return Page(readings[offset : offset + limit], len(readings))

    def known_cities(self) -> list[City]:
        self._reachable()
        return [reading.city for reading in self.latest_readings()]

    def ping(self) -> None:
        self._reachable()


def _matches(city: City, names: Sequence[str], ids: Sequence[str]) -> bool:
    if not names and not ids:
        return True
    return city.name.lower() in {name.strip().lower() for name in names} or city.id in ids


class FakeProvider:
    def __init__(self, readings: Sequence[WeatherReading] = (), *, down: bool = False) -> None:
        self._by_city = {reading.city.id: reading for reading in readings}
        self._down = down
        self.requested: list[City] = []
        self.calls = 0

    def fetch_current(self, cities: Sequence[City]) -> Collection:
        self.calls += 1
        self.requested = list(cities)
        if self._down:
            raise UpstreamUnavailableError("Open-Meteo answered 503")
        return Collection(
            readings=[self._by_city[c.id] for c in cities if c.id in self._by_city],
            failures=[CityFailure(c.label, "Invalid") for c in cities if c.id not in self._by_city],
        )


class FakeGeocoder:
    """Open-Meteo's geocoding, as far as the collector relies on it: a name (two characters match
    an exact name, three or more a name starting with them, case and accents aside), a region or
    country that must match exactly (a US state code reads as the state), and a country code."""

    def __init__(self, *places: City, down: bool = False) -> None:
        self._places = places
        self._down = down
        # Raised by every search when set: any failure of the geocoding API.
        self.error: ConnectorError | None = None
        self.searches = 0
        self.queries: list[tuple[str, str | None, str | None]] = []

    def search(
        self,
        name: str,
        limit: int,
        country_code: str | None = None,
        *,
        qualifier: str | None = None,
    ) -> list[City]:
        self.searches += 1
        self.queries.append((name, qualifier, country_code))
        if self.error:
            raise self.error
        if self._down:
            raise UpstreamUnavailableError("Could not reach the geocoder")
        return [
            place
            for place in self._places
            if _name_matches(name, place)
            and (country_code is None or place.country_code == country_code)
            and (qualifier is None or _fits(qualifier, place))
        ][:limit]


def _name_matches(name: str, place: City) -> bool:
    """ "Two characters match an exact name. Three or more use normalized prefix matching"
    (open-meteo.com/en/docs/geocoding-api)."""
    if len(name.strip()) < 3:
        return normalize(place.name) == normalize(name)
    return normalize(place.name).startswith(normalize(name))


def _fits(qualifier: str, place: City) -> bool:
    state = US_STATES.get(qualifier.upper())
    if state:
        return place.country_code == "US" and place.region == state
    names = (place.region, place.country, place.country_code)
    return qualifier.casefold() in {value.casefold() for value in names if value}
