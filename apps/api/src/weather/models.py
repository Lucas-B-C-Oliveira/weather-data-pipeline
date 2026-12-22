"""Domain models shared by every layer. They know nothing about any external API or database."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID


@dataclass(frozen=True, slots=True)
class City:
    name: str
    latitude: float
    longitude: float
    country_code: str | None = None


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
class Collection:
    """What a collection produced: valid readings, plus the cities that failed."""

    readings: list[WeatherReading] = field(default_factory=list)
    failures: list[CityFailure] = field(default_factory=list)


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
