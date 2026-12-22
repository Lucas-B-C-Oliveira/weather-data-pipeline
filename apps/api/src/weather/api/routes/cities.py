"""Where the weather is collected: the predefined cities and the lookup of any other."""

from typing import Annotated

from fastapi import APIRouter, Query

from weather.api.dependencies import GeocoderDep
from weather.api.problems import problem_response
from weather.api.schemas import Location
from weather.collect.cities import DEFAULT_CITIES
from weather.models import City

router = APIRouter(prefix="/v1", tags=["Cities"])


def _to_location(city: City) -> Location:
    return Location(
        name=city.name,
        country_code=city.country_code,
        latitude=city.latitude,
        longitude=city.longitude,
    )


@router.get("/cities", summary="List the predefined cities")
def list_cities() -> list[Location]:
    """The 10 cities attached to the exercise. A run that names no city collects these."""
    return [_to_location(city) for city in DEFAULT_CITIES]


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

    A run uses the first match, so this shows what a name will resolve to before collecting it.
    """
    return [_to_location(city) for city in geocoder.search(name, limit)]
