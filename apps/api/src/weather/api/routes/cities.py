"""Where the weather is collected: the cities known to the API, and the lookup of any other."""

from dataclasses import replace
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import AfterValidator

from weather import models
from weather.api.bulkhead import QUEUE_SECONDS, OpenMeteoThreads, run_in
from weather.api.dependencies import GeocoderDep, Names, Repository, credit_the_data
from weather.api.http_semantics import is_head
from weather.api.problems import (
    DATABASE_UNAVAILABLE_RESPONSE,
    UPSTREAM_UNAVAILABLE,
    problem_response,
)
from weather.api.rate_limit import LocationSearchLimiter
from weather.api.schemas import City, Location
from weather.attribution import LINK_HEADER
from weather.collect.cities import (
    DEFAULT_CITIES,
    MIN_NAME_LENGTH,
    CityQuery,
    GeocoderSearch,
    checked_city_name,
)
from weather.collect.collector import CANDIDATES, search_fitting
from weather.errors import ServiceBusyError

router = APIRouter(prefix="/v1", tags=["Cities"], dependencies=[Depends(credit_the_data)])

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
async def search_locations(  # noqa: PLR0913, PLR0917 - each one is part of the HTTP interface
    request: Request,
    geocoder: GeocoderDep,
    limiter: LocationSearchLimiter,
    open_meteo_threads: OpenMeteoThreads,
    name: Annotated[
        str,
        Query(min_length=MIN_NAME_LENGTH, max_length=100, examples=["Lisbon"]),
        AfterValidator(checked_city_name),
    ],
    limit: Annotated[int, Query(ge=1, le=10, description="At most this many places.")] = 5,
) -> list[Location] | Response:
    """Populated places with that name, from Open-Meteo's geocoding API, in its order except that
    a place bearing exactly the name asked may go first, as in a run: what a run would collect for
    that name is the first one listed. As many places are searched as a run searches, then the
    first `limit` are listed.

    Qualifiers narrow them exactly as a run does: `Springfield, Illinois`, `Springfield, IL`,
    `Cambridge, US`. They are sent to Open-Meteo, which filters by them; a two-letter code under
    which no place fits is tried again as a country (`Haifa, IL`). `display_name` names the
    places among themselves and the predefined cities.

    Limited per minute: a search is one Open-Meteo call, or two when a two-letter code is tried
    again as a country. A `HEAD` makes no call and takes no slot: it answers `200` (or the `422` or
    `429` a `GET` would get now) without `Content-Length`, which only the search could tell (RFC
    9110, section 9.3.2).
    """
    if is_head(request):
        limiter.check()
        head = Response(media_type="application/json", headers={"Link": LINK_HEADER})
        del head.headers["content-length"]
        return head
    slot = limiter.acquire()
    query = CityQuery.parse(name)
    # As many as a run asks for, whatever `limit`: the place a run would choose may not be among
    # Open-Meteo's first few (an exact name behind prefix matches).
    count = CANDIDATES

    def search(each: GeocoderSearch) -> list[models.City]:
        return geocoder.search(each.name, count, each.country_code, qualifier=each.qualifier)

    try:
        _, fitting = await run_in(
            open_meteo_threads, partial(search_fitting, query, search), queue_seconds=QUEUE_SECONDS
        )
    except ServiceBusyError:
        limiter.release(slot)  # it never reached Open-Meteo
        raise
    fitting = fitting[:limit]
    if fitting and query.found_by_name_alone(fitting[0]):
        # What a run would collect for this name alone.
        fitting[0] = replace(fitting[0], resolves_by_name=True)
    names = models.CityNames([*DEFAULT_CITIES, *fitting])
    return [Location.from_domain(city, names) for city in fitting]
