"""Collection runs: each one collects the current weather and records what happened."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from weather.api.dependencies import Collector, Repository
from weather.api.parameters import OffsetQuery
from weather.api.problems import problem_response
from weather.api.rate_limit import limit_collection_runs
from weather.api.schemas import CollectionRun, CollectionRunPage, CollectionRunRequest
from weather.errors import CollectionRunNotFoundError
from weather.runs import execute_run

router = APIRouter(prefix="/v1/collection-runs", tags=["Collection runs"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Collect the current weather",
    response_description="The collection run, whatever its outcome. `Location` points to it.",
    dependencies=[Depends(limit_collection_runs)],
    responses={
        429: problem_response(
            429,
            "At most 10 collections per minute, to spare Open-Meteo's quota. Try again in 12 s.",
            headers={
                "Retry-After": {
                    "description": "Seconds to wait before collecting again.",
                    "schema": {"type": "integer", "example": 12},
                }
            },
        )
    },
)
def create_collection_run(
    response: Response,
    collector: Collector,
    repository: Repository,
    request: CollectionRunRequest | None = None,
) -> CollectionRun:
    """Fetch the current weather of the given cities (or of the 10 predefined ones) and store it.

    Answers `201` whatever the collection's outcome: a city that cannot be found, or an Open-Meteo
    outage, is part of the run's outcome (`status` and `failures`), not an error of this request.
    The request itself can still be refused: an invalid body (`422`), or too many collections
    (`429`).

    Collecting twice within the same 15-minute window updates the readings instead of
    duplicating them.

    Collections are limited per minute, across every caller
    (`WEATHER_COLLECTION_RUNS_PER_MINUTE`, 10 by default): each one spends Open-Meteo's quota.
    Past the limit the answer is `429`, with `Retry-After`.
    """
    run = execute_run(collector, repository, request.cities if request else [])
    response.headers["Location"] = f"{router.prefix}/{run.id}"
    return CollectionRun.from_domain(run)


@router.get("", summary="List collection runs, newest first")
def list_collection_runs(
    repository: Repository,
    limit: Annotated[int, Query(ge=1, le=100, description="Page size.")] = 20,
    offset: OffsetQuery = 0,
) -> CollectionRunPage:
    page = repository.list_runs(limit=limit, offset=offset)
    return CollectionRunPage(
        items=[CollectionRun.from_domain(run) for run in page.items],
        total=page.total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{collection_run_id}",
    summary="Get one collection run",
    responses={404: problem_response(404, "No collection run 0193d5c2-… exists.")},
)
def get_collection_run(collection_run_id: UUID, repository: Repository) -> CollectionRun:
    run = repository.get_run(collection_run_id)
    if run is None:
        raise CollectionRunNotFoundError(f"No collection run {collection_run_id} exists.")
    return CollectionRun.from_domain(run)
