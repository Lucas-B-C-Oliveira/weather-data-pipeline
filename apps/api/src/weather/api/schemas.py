"""Request and response bodies. Their descriptions and examples are what the OpenAPI docs show."""

from dataclasses import asdict
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
)

from weather import models
from weather.collect.cities import MIN_NAME_LENGTH, CityQuery, checked_city_name, checked_text
from weather.models import RunStatus
from weather.process.freshness import Freshness, age_minutes, freshness
from weather.process.report import ReportRow

MAX_CITIES_PER_RUN = 25

# The name before any comma needs 2 characters: Open-Meteo finds nothing for fewer. Control
# characters are refused before surrounding spaces are stripped, so a trailing tab or line break
# is refused too, not silently dropped.
CityName = Annotated[
    str,
    BeforeValidator(lambda value: checked_text(value) if isinstance(value, str) else value),
    StringConstraints(strip_whitespace=True, min_length=MIN_NAME_LENGTH, max_length=100),
    AfterValidator(checked_city_name),
]


class Order(StrEnum):
    ASC = "asc"
    DESC = "desc"


class Schema(BaseModel):
    model_config = ConfigDict(frozen=True)


CITY_ID = Field(
    description="The city's identity: `geonames:<id>`, its GeoNames id. Names are not unique "
    "(there are many Springfields); ids are. Cities stored before ids existed have "
    "`legacy:<name>`.",
    examples=["geonames:4250542"],
)
REGION = Field(
    description="State, province or region (GeoNames' first-level division), when known. With "
    "`country`, it tells namesakes apart.",
    examples=["Illinois"],
)
DISPLAY_NAME = Field(
    description="How to show the city, the same in every answer, the CSV and the charts: its "
    "name alone when that identifies it (its bare name finds it, and no other known city has the "
    "name); otherwise with its region and country, `Paris (Texas, United States)`, and its id "
    "when even those are shared.",
    examples=["Springfield (Illinois, United States)"],
)


class Location(Schema):
    id: str = CITY_ID
    name: str = Field(examples=["Springfield"])
    display_name: str = DISPLAY_NAME
    region: str | None = REGION
    country: str | None = Field(description="Country name, when known.", examples=["United States"])
    country_code: str | None = Field(
        description="ISO 3166-1 alpha-2 code, when known.", examples=["US"]
    )
    latitude: float = Field(ge=-90, le=90, examples=[39.80172])
    longitude: float = Field(ge=-180, le=180, examples=[-89.64371])

    @classmethod
    def from_domain(cls, city: models.City, names: models.CityNames) -> Self:
        return cls(
            id=city.id,
            name=city.name,
            display_name=names(city),
            region=city.region,
            country=city.country,
            country_code=city.country_code,
            latitude=city.latitude,
            longitude=city.longitude,
        )


class City(Location):
    predefined: bool = Field(
        description="One of the 10 cities a run collects when it names none.", examples=[False]
    )


class QualityStatus(StrEnum):
    OK = "ok"
    SUSPECT = "suspect"


class Quality(Schema):
    """Whether the values looked right when they were collected. Suspect readings are still served,
    with the reasons. How old a reading is now is `freshness`, judged on every request."""

    status: QualityStatus = Field(
        description="`ok`, or `suspect` when at least one check failed: see `issues`."
    )
    issues: list[str] = Field(
        examples=[["Humidity 140 % is outside the plausible range (0 to 100 %)"]],
        description="Why the reading is suspect: implausible values, a timestamp already old or in "
        "the future when collected, data for another place. Empty when `status` is `ok`.",
    )

    @classmethod
    def from_issues(cls, issues: list[str]) -> Quality:
        return cls(status=QualityStatus.SUSPECT if issues else QualityStatus.OK, issues=issues)


class FreshnessInfo(Schema):
    """How current the reading is at the moment of this request."""

    status: Freshness = Field(
        description="`fresh` up to 30 minutes old (Open-Meteo's current values cover 15-minute "
        "steps: in practice, this one or the one before), `ageing` up to 3 hours, then `stale`: "
        "worth collecting again.",
        examples=["stale"],
    )
    age_minutes: int = Field(ge=0, description="Minutes since `observed_at`.", examples=[312])

    @classmethod
    def at(cls, observed_at: datetime, now: datetime) -> FreshnessInfo:
        return cls(status=freshness(observed_at, now), age_minutes=age_minutes(observed_at, now))


class Reading(Schema):
    """The weather of one city at one time. Fahrenheit and mph are calculated from the metric
    values."""

    city_id: str = CITY_ID
    city: str = Field(description="The city's name. Not unique: see `city_id`.", examples=["Tokyo"])
    display_name: str = DISPLAY_NAME
    region: str | None = REGION
    country: str | None = Field(description="Country name, when known.", examples=["Japan"])
    country_code: str | None = Field(description="ISO 3166-1 alpha-2 code.", examples=["JP"])
    latitude: float = Field(examples=[35.6895])
    longitude: float = Field(examples=[139.6917])
    observed_at: datetime = Field(
        description="The time the values are valid for, in UTC (Open-Meteo's `current.time`, "
        '"the moment at which the data is valid"; in practice the latest 15-minute step at or '
        "before the request, which Open-Meteo does not document; its `interval` looks "
        "backwards). Open-Meteo's current conditions are weather-model "
        "values, not a station's observation: 15-minutely model data in Central Europe and North "
        "America, hourly data interpolated elsewhere.",
        examples=["2026-12-22T12:00:00Z"],
    )
    temperature_celsius: float = Field(description="Air temperature 2 m above ground.")
    temperature_fahrenheit: float = Field(description="`°C * 9/5 + 32`, rounded to 0.1.")
    humidity_percent: float = Field(description="Relative humidity 2 m above ground.")
    wind_speed_mps: float = Field(description="Wind speed 10 m above ground, in m/s.")
    wind_speed_mph: float = Field(description="`m/s * 2.236936`, rounded to 0.1.")
    quality: Quality
    freshness: FreshnessInfo

    @classmethod
    def from_report_row(cls, row: ReportRow, now: datetime) -> Self:
        """One row of the report, with its `issues` summarised as `quality` and its age at `now`."""
        return cls.model_validate(
            {
                **asdict(row),
                "quality": Quality.from_issues(list(row.issues)),
                "freshness": FreshnessInfo.at(row.observed_at, now),
            }
        )


class RankedReading(Reading):
    rank: int = Field(ge=1, description="Position in the requested ordering, from 1.")


class CityFailure(Schema):
    city: str = Field(examples=["Xanadu Prime"])
    reason: str = Field(examples=["City not found"])


class CityResolution(Schema):
    """Which place a requested name became, and the others it could have meant."""

    query: str = Field(description="The name as requested.", examples=["Springfield"])
    city: Location = Field(
        description="The place collected: a predefined city, or Open-Meteo's first populated "
        "place for `query` that fits its qualifiers. Open-Meteo matches three or more characters "
        "by name prefix, so that place may bear a longer name; one bearing exactly the name asked "
        "goes first unless it has under a tenth of the first's population, or none recorded."
    )
    name_matches_query: bool = Field(
        description="Whether `city` bears the name asked, case and accents aside. False when "
        "Open-Meteo found a longer name by prefix (`Lond` gave London) or the city goes by another "
        "name (`Moskva` is Moscow). Its `display_name` is then its name alone only if that name "
        "already finds it (a predefined city, or one collected by its own name) and no other "
        "known city shares it; otherwise it adds its region and country.",
        examples=[True],
    )
    alternatives: list[Location] = Field(
        description="Other places with that name, in Open-Meteo's order. To collect one, name it "
        'with its region or country: `"Springfield, Illinois"`, `"Springfield, US"`.'
    )

    @classmethod
    def from_domain(cls, resolution: models.CityResolution, names: models.CityNames) -> Self:
        """`names` knows the stored cities; the alternatives, which share a name with the city,
        are named among themselves too."""
        among = names.including([resolution.city, *resolution.alternatives])
        return cls(
            query=resolution.query,
            city=Location.from_domain(resolution.city, names),
            name_matches_query=CityQuery.parse(resolution.query).names(resolution.city),
            alternatives=[Location.from_domain(city, among) for city in resolution.alternatives],
        )


class CollectionRun(Schema):
    """The record of one collection: what was asked, what came back and what failed."""

    id: UUID
    status: RunStatus = Field(
        description="`succeeded`: every city collected. `partial`: some failed. "
        "`failed`: none collected."
    )
    requested_cities: list[str] = Field(
        description="The names asked for, or the 10 predefined cities when none was named.",
        examples=[["Tokyo", "Lisbon", "Xanadu Prime"]],
    )
    readings_collected: int = Field(ge=0, description="Cities collected.", examples=[2])
    failures: list[CityFailure] = Field(description="Every city not collected, and why.")
    resolutions: list[CityResolution] = Field(
        description="Which place each requested name became, in request order. A failed city "
        "is named in `failures` by its request (not found) or by its full name (no weather)."
    )
    started_at: datetime = Field(description="UTC.")
    finished_at: datetime = Field(description="UTC.")
    duration_ms: int = Field(ge=0, examples=[412])

    @classmethod
    def from_domain(cls, run: models.CollectionRun, names: models.CityNames) -> CollectionRun:
        return cls(
            id=run.id,
            status=run.status,
            requested_cities=run.requested_cities,
            readings_collected=run.readings_collected,
            failures=[CityFailure(city=f.city, reason=f.reason) for f in run.failures],
            resolutions=[CityResolution.from_domain(r, names) for r in run.resolutions],
            started_at=run.started_at,
            finished_at=run.finished_at,
            duration_ms=round((run.finished_at - run.started_at).total_seconds() * 1000),
        )


class CollectionRunRequest(Schema):
    # A field this body does not have (`{"city": [...]}` for `cities`) is a mistake to report
    # (`422`), not a request to collect the 10 predefined cities.
    model_config = ConfigDict(frozen=True, extra="forbid")

    cities: list[CityName] = Field(
        default_factory=list,
        max_length=MAX_CITIES_PER_RUN,
        description="City names. Predefined cities use their known coordinates; any other name is "
        "geocoded with Open-Meteo, and its first populated place that fits is collected, or "
        "the first bearing exactly that name when not far smaller (see "
        "`resolutions` in the "
        'answer). Narrow a name down with its region or country: `"Springfield, Illinois"`, '
        '`"Springfield, IL"`, `"Cambridge, US"`. Leave empty to collect the 10 predefined cities.',
        examples=[["Tokyo", "Lisbon", "Springfield, Illinois"]],
    )


class Page[T: BaseModel](Schema):
    items: list[T]
    total: int = Field(ge=0, description="Items in the whole result, across every page.")
    limit: int = Field(description="The page size asked for.")
    offset: int = Field(description="Items skipped before this page.")


class Health(Schema):
    """Only ever `ok`: when the database is unreachable the answer is a `503` problem instead."""

    status: Literal["ok"]
    database: Literal["ok"]


class CollectionRunPage(Page[CollectionRun]):
    """One page of collection runs."""


class ReadingPage(Page[Reading]):
    """One page of readings."""
