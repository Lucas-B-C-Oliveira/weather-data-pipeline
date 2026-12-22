"""Where the weather is collected: the cities known to the API, and the lookup of any other."""

from typing import Annotated

from fastapi import APIRouter, Query

from weather import models
from weather.api.dependencies import GeocoderDep, Repository
from weather.api.problems import problem_response
from weather.api.schemas import City, Location
from weather.collect.cities import DEFAULT_CITIES

router = APIRouter(prefix="/v1", tags=["Cities"])

PREDEFINED_IDS = frozenset(city.id for city in DEFAULT_CITIES)


@router.get("/cities", summary="List every known city")
def list_cities(repository: Repository) -> list[City]:
    """The predefined cities and every city collected before, by name, namesakes apart.

    `predefined` marks the 10 cities a run collects when it names none.
    """
    cities: dict[str, models.City] = {}
    for city in (*DEFAULT_CITIES, *repository.known_cities()):
        cities.setdefault(city.id, city)
    return [
        City(**Location.from_domain(city).model_dump(), predefined=city.id in PREDEFINED_IDS)
        for city in sorted(cities.values(), key=lambda c: (c.name.casefold(), c.label, c.id))
    ]


@router.get("/predefined-cities", summary="List the predefined cities")
def list_predefined_cities() -> list[Location]:
    """The 10 cities attached to the exercise. A run that names no city collects these."""
    return [Location.from_domain(city) for city in DEFAULT_CITIES]


@router.get(
    "/locations",
    summary="Find a city's coordinates by name",
    responses={502: problem_response(502, "An upstream API failed: Could not reach …")},
)
def search_locations(
    geocoder: GeocoderDep,
    name: Annotated[str, Query(min_length=2, max_length=100, examples=["Lisbon"])],
    limit: Annotated[int, Query(ge=1, le=10, description="At most this many places.")] = 5,
) -> list[Location]:
    """Places matching the name, best match first, from Open-Meteo's geocoding API.

    A run collects the first match, so this shows what a name will resolve to, and how to name the
    others (`"Springfield, Illinois"`), before collecting it.
    """
    return [Location.from_domain(city) for city in geocoder.search(name, limit)]
