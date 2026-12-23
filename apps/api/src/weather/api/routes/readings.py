"""The full history of readings."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from weather.api.dependencies import Clock, Names, Repository
from weather.api.parameters import CitiesQuery, CityIdsQuery, OffsetQuery
from weather.api.problems import DATABASE_UNAVAILABLE_RESPONSE
from weather.api.schemas import Reading, ReadingPage
from weather.attribution import LINK_HEADER
from weather.process.report import build_report

router = APIRouter(
    prefix="/v1/readings", tags=["Readings"], responses={503: DATABASE_UNAVAILABLE_RESPONSE}
)


@router.get("", summary="List the reading history, newest first")
def list_readings(  # noqa: PLR0913, PLR0917 - each one is part of the HTTP interface
    response: Response,
    repository: Repository,
    names: Names,
    clock: Clock,
    cities: CitiesQuery = [],  # noqa: B006 - FastAPI copies defaults, so this list is never shared
    city_ids: CityIdsQuery = [],  # noqa: B006
    limit: Annotated[int, Query(ge=1, le=500, description="Page size.")] = 100,
    offset: OffsetQuery = 0,
) -> ReadingPage:
    """Every reading ever stored, one per city and time it is valid for (in practice, one per
    15-minute step). Paginate with `offset`.

    `city` matches every namesake; `city_id` picks one city.
    """
    page = repository.list_readings(cities=cities, city_ids=city_ids, limit=limit, offset=offset)
    now = clock()
    response.headers["Link"] = LINK_HEADER  # the data's credit and licence
    return ReadingPage(
        items=[
            Reading.from_report_row(row, now) for row in build_report(page.items, name_of=names)
        ],
        total=page.total,
        limit=limit,
        offset=offset,
    )
