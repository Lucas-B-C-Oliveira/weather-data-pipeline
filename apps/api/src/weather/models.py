"""Domain models shared by every layer. They know nothing about any external API or database."""

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID


@dataclass(frozen=True, slots=True)
class City:
    """A place weather is collected for. `id` is its identity: many places share a name."""

    # `geonames:<id>`, the id Open-Meteo's geocoding gives, which is the GeoNames id as observed
    # (New York is 5128581 in both); Open-Meteo documents it only as a "Unique ID for this
    # location". Cities stored before ids existed have `legacy:<name>` (migration 0004) until a
    # run resolves a place of that name within 25 km and stores its weather (`collect/cities.py`).
    # While the geocoder cannot be reached, it is collected under its legacy id: only the geocoder
    # knows its GeoNames id.
    id: str
    name: str
    latitude: float
    longitude: float
    country_code: str | None = None
    country: str | None = None
    # The first-level division: a state, province or region, such as "Illinois".
    region: str | None = None
    # Whether its name alone, unqualified, finds this city: a predefined city, or one a run
    # resolved from its bare name, that name being the city's ("Springfield" -> Springfield,
    # Missouri). Not one found only through a qualifier ("Paris, US" is Paris, Texas: "Paris" alone
    # is Paris, France), nor one bearing another name than the one asked ("Spri" -> Springfield):
    # such a city is named bare only if its own name already finds it (a predefined city, or one
    # collected by its own name). A fact about how the city is named, not part of what it is, so
    # it takes no part in equality.
    resolves_by_name: bool = field(default=False, compare=False)
    # Its number of inhabitants, from the geocoder (None when unknown): it ranks namesakes when a
    # place is resolved (`collect/collector.py`), and is not stored.
    population: int | None = field(default=None, compare=False)

    @property
    def place(self) -> str:
        """`Illinois, United States`: what tells the city from its namesakes. The region is left
        out when it only repeats the name ("Tokyo, Tokyo"); empty when nothing is known."""
        parts = []
        if self.region and _plain(self.region) != _plain(self.name):
            parts.append(self.region)
        if self.country or self.country_code:
            parts.append(self.country or self.country_code or "")
        return ", ".join(parts)

    @property
    def label(self) -> str:
        """`Springfield, Illinois, United States`: the name, plus what tells it from namesakes."""
        return ", ".join(part for part in (self.name, self.place) if part)


def _plain(text: str) -> str:
    """Case and accents ignored: a region "Asuncion" only repeats the city "Asunción"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


class CityNames:
    """How a city is named wherever it is shown: the API's JSON (`display_name`), the CSV, the
    charts, the script's output and the web app. One rule, so a city reads the same everywhere.

    Its name alone when that identifies it: the bare name finds this city (`resolves_by_name`)
    and no other known city has the same name. Otherwise the name plus its region and country,
    `Paris (Texas, United States)`; plus its id when even those are shared or unknown. "Known" is
    what the caller knows: every stored city for the API, this run's cities for the script.
    """

    def __init__(self, known: Iterable[City]) -> None:
        self._known = tuple(known)
        self._ids_by_name: dict[str, set[str]] = {}
        self._ids_by_place: dict[tuple[str, str], set[str]] = {}
        # Whether a known city's name alone finds it: a copy kept elsewhere (an old run's record)
        # may predate that.
        self._found_by_name = {city.id for city in self._known if city.resolves_by_name}
        for city in self._known:
            self._ids_by_name.setdefault(_plain(city.name), set()).add(city.id)
            self._ids_by_place.setdefault(_place_key(city), set()).add(city.id)

    def including(self, cities: Iterable[City]) -> CityNames:
        """The same rule, with these cities known too: places that are not stored, such as a
        search's results, named among themselves."""
        return CityNames([*self._known, *cities])

    def __call__(self, city: City) -> str:
        namesakes = self._ids_by_name.get(_plain(city.name), set()) - {city.id}
        found_by_name = city.resolves_by_name or city.id in self._found_by_name
        if found_by_name and not namesakes:
            return city.name
        same_place = self._ids_by_place.get(_place_key(city), set()) - {city.id}
        if not city.place:
            return f"{city.name} ({city.id})"
        if same_place:
            return f"{city.name} ({city.place}, {city.id})"
        return f"{city.name} ({city.place})"


def _place_key(city: City) -> tuple[str, str]:
    return _plain(city.name), _plain(city.place)


# How far ahead of our clock a reading's time may be and still be current: clocks disagree a
# little. Further ahead, it is a doubtful value: kept, flagged, never shown as the latest.
MAX_CLOCK_SKEW = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class WeatherReading:
    """The weather of one city at one time (`observed_at`), always in metric units and UTC.

    Open-Meteo's current conditions are weather-model values, not a station's observation:
    `observed_at` is the time they are valid for (see `collect/quality.py`).
    """

    city: City
    observed_at: datetime
    temperature_c: float
    humidity_percent: float
    wind_speed_mps: float
    # Reasons to doubt the values (see collect/quality.py). Empty when the reading looks right.
    issues: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CityFailure:
    """A city that could not be collected, and why."""

    city: str
    reason: str


@dataclass(frozen=True, slots=True)
class CityResolution:
    """Which place a requested name became, and the other places it could have meant."""

    query: str
    city: City
    alternatives: tuple[City, ...] = ()


@dataclass(frozen=True, slots=True)
class Collection:
    """What a collection produced: valid readings, the cities that failed, and how each requested
    name was resolved to a place."""

    readings: list[WeatherReading] = field(default_factory=list)
    failures: list[CityFailure] = field(default_factory=list)
    resolutions: list[CityResolution] = field(default_factory=list)
    # GeoNames id -> the legacy id it replaces: a city stored by name, now identified.
    supersedes: dict[str, str] = field(default_factory=dict)


class RunStatus(StrEnum):
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class CollectionRun:
    """The audit record of one collection: what was asked, what came back, what failed."""

    id: UUID
    requested_cities: list[str]
    readings_collected: int
    failures: list[CityFailure]
    started_at: datetime
    finished_at: datetime
    resolutions: list[CityResolution] = field(default_factory=list)

    @property
    def status(self) -> RunStatus:
        if self.readings_collected == 0:
            return RunStatus.FAILED
        return RunStatus.PARTIAL if self.failures else RunStatus.SUCCEEDED


@dataclass(frozen=True, slots=True)
class Page[T]:
    """One page of a longer result, with the size of the whole result."""

    items: list[T]
    total: int
