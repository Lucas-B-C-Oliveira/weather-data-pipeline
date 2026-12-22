"""Runs: each one collects the current weather and records what happened."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from weather.api.dependencies import Collector, Repository
from weather.api.problems import problem_response
from weather.api.rate_limit import limit_runs
from weather.api.schemas import Run, RunPage, RunRequest
from weather.errors import RunNotFoundError
from weather.runs import execute_run

router = APIRouter(prefix="/v1/runs", tags=["Runs"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Collect the current weather",
    response_description="The run, whatever its outcome. Its `Location` header points to it.",
    dependencies=[Depends(limit_runs)],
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
def create_run(
    response: Response,
    collector: Collector,
    repository: Repository,
    request: RunRequest | None = None,
) -> Run:
    """Fetch the current weather of the given cities (or of the 10 predefined ones) and store it.

    Always answers `201`: a city that cannot be found, or an Open-Meteo outage, is part of the
    run's outcome (`status` and `failures`), not an error of this request.

    Collecting twice within the same 15-minute window updates the readings instead of
    duplicating them.

    Collections are limited per minute, across every caller (`WEATHER_RUNS_PER_MINUTE`, 10 by
    default): each one spends Open-Meteo's quota. Past the limit the answer is `429`, with
    `Retry-After`.
    """
    run = execute_run(collector, repository, request.cities if request else [])
    response.headers["Location"] = f"{router.prefix}/{run.id}"
    return Run.from_domain(run)


@router.get("", summary="List runs, newest first")
def list_runs(
    repository: Repository,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RunPage:
    page = repository.list_runs(limit=limit, offset=offset)
    return RunPage(
        items=[Run.from_domain(run) for run in page.items],
        total=page.total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{run_id}",
    summary="Get one run",
    responses={404: problem_response(404, "No run 0193d5c2-… exists.")},
)
def get_run(run_id: UUID, repository: Repository) -> Run:
    run = repository.get_run(run_id)
    if run is None:
        raise RunNotFoundError(f"No run {run_id} exists.")
    return Run.from_domain(run)
