"""Where the weather is collected: the cities known to the API, and the lookup of any other."""

from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from weather import models
from weather.api.dependencies import GeocoderDep, Names, Repository
from weather.api.http_semantics import is_head
from weather.api.problems import (
    DATABASE_UNAVAILABLE_RESPONSE,
    UPSTREAM_UNAVAILABLE,
    problem_response,
)
from weather.api.rate_limit import LocationSearchLimiter
from weather.api.schemas import City, Location
from weather.collect.cities import DEFAULT_CITIES, CityQuery
from weather.collect.collector import CANDIDATES

router = APIRouter(prefix="/v1", tags=["Cities"])

PREDEFINED_IDS = frozenset(city.id for city in DEFAULT_CITIES)


@router.get(
    "/cities",
    summary="List every known city",
    responses={503: DATABASE_UNAVAILABLE_RESPONSE},
)
def list_cities(repository: Repository, names: Names) -> list[City]:
    """The predefined cities and every city collected before, by name, namesakes apart.

    `predefined` marks the 10 cities a run collects when it names none.
    """
    cities: dict[str, models.City] = {}
    for city in (*DEFAULT_CITIES, *repository.known_cities()):
        cities.setdefault(city.id, city)
    return [
        City(**Location.from_domain(city, names).model_dump(), predefined=city.id in PREDEFINED_IDS)
        for city in sorted(cities.values(), key=lambda c: (c.name.casefold(), c.label, c.id))
    ]


@router.get(
    "/predefined-cities",
    summary="List the predefined cities",
    responses={503: DATABASE_UNAVAILABLE_RESPONSE},
)
def list_predefined_cities(names: Names) -> list[Location]:
    """The 10 cities attached to the exercise. A run that names no city collects these.

    `display_name` follows the rule of every other answer, so it needs the stored cities: a
    namesake collected since ("Paris, US") qualifies the predefined one too.
    """
    return [Location.from_domain(city, names) for city in DEFAULT_CITIES]


@router.get(
    "/locations",
    summary="Find a city's coordinates by name",
    response_model=list[Location],
    responses={
        429: problem_response(
            429,
            "At most 30 place searches per minute, to spare Open-Meteo's quota. Try again in 8 s.",
            headers={
                "Retry-After": {
                    "description": "Seconds to wait before searching again.",
                    "schema": {"type": "integer", "example": 8},
                }
            },
        ),
        502: problem_response(502, UPSTREAM_UNAVAILABLE),
        503: problem_response(
            503,
            "Open-Meteo's call quota for this server is spent. Try again in 120 s.",
            headers={
                "Retry-After": {
                    "description": "Seconds until the quota frees, when known.",
                    "schema": {"type": "integer", "example": 120},
                }
            },
        ),
    },
)
def search_locations(
    request: Request,
    geocoder: GeocoderDep,
    limiter: LocationSearchLimiter,
    name: Annotated[str, Query(min_length=2, max_length=100, examples=["Lisbon"])],
    limit: Annotated[int, Query(ge=1, le=10, description="At most this many places.")] = 5,
) -> list[Location] | Response:
    """Places with that name, best match first, from Open-Meteo's geocoding API.

    Qualifiers narrow them as a run does: `Springfield, Illinois`, `Springfield, IL`,
    `Cambridge, US`. Without one, a run collects the first place listed here; with one, the
    first that fits, which a run may also find by searching that country when it is not among
    Open-Meteo's first 10 matches. `display_name` names the places among themselves and the
    predefined cities.

    Limited per minute: each search is an Open-Meteo call. A `HEAD` makes no call and takes no
    slot: it answers `200` (or the `422` or `429` a `GET` would get now) without `Content-Length`,
    which only the search could tell (RFC 9110, section 9.3.2).
    """
    if is_head(request):
        limiter.check()
        head = Response(media_type="application/json")
        del head.headers["content-length"]
        return head
    limiter.acquire()
    query = CityQuery.parse(name)
    places = geocoder.search(query.name, CANDIDATES if query.qualifiers else limit)
    fitting = [city for city in places if query.matches(city)][:limit]
    if fitting and not query.qualifiers:
        # What a run would collect for this name alone.
        fitting[0] = replace(fitting[0], resolves_by_name=True)
    names = models.CityNames([*DEFAULT_CITIES, *fitting])
    return [Location.from_domain(city, names) for city in fitting]
