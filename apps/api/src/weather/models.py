"""Domain models shared by every layer. They know nothing about any external API or database."""

import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID


@dataclass(frozen=True, slots=True)
class City:
    """A place weather is collected for. `id` is its identity: many places share a name."""

    # `geonames:<id>`, the GeoNames id Open-Meteo's geocoding gives. Cities stored before ids
    # existed have `legacy:<name>` (migration 0004) until they are collected again.
    id: str
    name: str
    latitude: float
    longitude: float
    country_code: str | None = None
    country: str | None = None
    # The first-level division: a state, province or region, such as "Illinois".
    region: str | None = None

    @property
    def label(self) -> str:
        """`Springfield, Illinois, United States`: the name, plus what tells it from namesakes."""
        parts = [self.name]
        if self.region and _plain(self.region) != _plain(self.name):
            parts.append(self.region)
        if self.country or self.country_code:
            parts.append(self.country or self.country_code or "")
        return ", ".join(parts)


def _plain(text: str) -> str:
    """Case and accents ignored: a region "Asuncion" only repeats the city "Asunción"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


@dataclass(frozen=True, slots=True)
class WeatherReading:
    """One observation of one city, always in metric units and UTC."""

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
