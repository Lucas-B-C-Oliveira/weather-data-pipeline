"""The full history of readings."""

from typing import Annotated

from fastapi import APIRouter, Query

from weather.api.dependencies import Repository
from weather.api.schemas import Reading, ReadingPage
from weather.process.report import build_report

router = APIRouter(prefix="/v1/readings", tags=["Readings"])


@router.get("", summary="List the reading history, newest first")
def list_readings(
    repository: Repository,
    city: Annotated[str | None, Query(description="Only this city.", examples=["Tokyo"])] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReadingPage:
    """Every reading ever stored, one per city and 15-minute window. Paginate with `offset`."""
    page = repository.list_readings(city=city, limit=limit, offset=offset)
    rows = build_report(page.items).to_dict("records")
    return ReadingPage(
        items=[Reading.from_report_row(row) for row in rows],
        total=page.total,
        limit=limit,
        offset=offset,
    )
