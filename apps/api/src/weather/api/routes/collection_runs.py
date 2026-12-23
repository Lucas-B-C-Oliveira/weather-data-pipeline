"""Collection runs: each one collects the current weather and records what happened."""

import threading
from collections.abc import Callable
from functools import partial
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from weather.api.bulkhead import QUEUE_SECONDS, OpenMeteoThreads, run_in
from weather.api.dependencies import Collector, Names, Repository, credit_the_data
from weather.api.parameters import OffsetQuery
from weather.api.problems import DATABASE_UNAVAILABLE_RESPONSE, problem_response
from weather.api.rate_limit import CollectionRunLimiter
from weather.api.schemas import CollectionRun, CollectionRunPage, CollectionRunRequest
from weather.collect.cities import city_names
from weather.errors import CollectionRunNotFoundError, DatabaseUnavailableError, ServiceBusyError
from weather.runs import (
    SHUTDOWN_RETRY_SECONDS,
    SHUTTING_DOWN,
    RunsInFlight,
    StoredRun,
    execute_run,
)

# Each run names the places it resolved: location data, credited like the weather.
router = APIRouter(
    prefix="/v1/collection-runs",
    tags=["Collection runs"],
    dependencies=[Depends(credit_the_data)],
)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Collect the current weather",
    response_description="The collection run, whatever its outcome. `Location` points to it.",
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
        ),
        503: DATABASE_UNAVAILABLE_RESPONSE,
    },
)
async def create_collection_run(  # noqa: PLR0913, PLR0917 - each one is part of the HTTP interface
    http_request: Request,
    response: Response,
    collector: Collector,
    repository: Repository,
    limiter: CollectionRunLimiter,
    open_meteo_threads: OpenMeteoThreads,
    request: CollectionRunRequest | None = None,
) -> CollectionRun:
    """Fetch the current weather of the given cities (or of the 10 predefined ones) and store it.

    Answers `201` whatever the collection's outcome: a city that cannot be found, or an Open-Meteo
    outage, is part of the run's outcome (`status` and `failures`), not an error of this request.
    The request itself can still be refused: an invalid body (`422`), too many collections
    (`429`), a database that cannot be reached (`503`, checked before Open-Meteo is called), or a
    server too busy to start it within 5 s, or shutting down (`503`, with `Retry-After`). If the
    database stops answering while it confirms the save, and still cannot say afterwards whether
    the run was stored, the answer is a `503` with `Location` naming the run: `GET` it before
    collecting again.

    Collecting twice within the same 15-minute step updates the readings instead of duplicating
    them: Open-Meteo stamps its current values with the latest step at or before the request
    (observed; its docs say only "the moment at which the data is valid"). A retried POST
    collects again: it is not idempotent.

    Collections are limited per minute, across every caller (`WEATHER_COLLECTION_RUNS_PER_MINUTE`,
    10 by default): each one spends Open-Meteo's quota. Past the limit the answer is `429`, with
    `Retry-After`, at once: the slot is taken before the request waits for a thread. One refused
    with `422` never takes a slot, and one refused with `503` before collecting gives it back; once
    collecting starts the slot is spent, even if the connector's own quota count refuses every call
    before it is sent.

    A collection starts no call to Open-Meteo once `WEATHER_COLLECTION_TIME_LIMIT_SECONDS` are
    spent; the cities not reached by then fail, saying so.
    """
    state = http_request.app.state
    if state.runs_in_flight.closing:
        raise ServiceBusyError(SHUTTING_DOWN, retry_after_seconds=SHUTDOWN_RETRY_SECONDS)
    slot = limiter.acquire()
    collecting = threading.Event()
    try:
        stored = await run_in(
            open_meteo_threads,
            partial(
                _collect,
                state.runs_in_flight,
                partial(
                    execute_run,
                    collector,
                    repository,
                    request.cities if request else [],
                    before_collecting=collecting.set,
                    time_limit_seconds=state.collection_time_limit_seconds,
                ),
            ),
            queue_seconds=QUEUE_SECONDS,
        )
    except DatabaseUnavailableError, ServiceBusyError:
        if not collecting.is_set():
            limiter.release(slot)  # refused before Open-Meteo was called
        raise
    response.headers["Location"] = f"{router.prefix}/{stored.run.id}"
    # Named from what the run already knows: no second read that could fail once it is stored.
    return CollectionRun.from_domain(stored.run, city_names(stored.known_cities))


def _collect(runs: RunsInFlight, run: Callable[[], StoredRun]) -> StoredRun:
    """The run, counted among those the server waits for before closing the database."""
    with runs.tracking():
        return run()


@router.get(
    "",
    summary="List collection runs, newest first",
    responses={503: DATABASE_UNAVAILABLE_RESPONSE},
)
def list_collection_runs(
    repository: Repository,
    names: Names,
    limit: Annotated[int, Query(ge=1, le=100, description="Page size.")] = 20,
    offset: OffsetQuery = 0,
) -> CollectionRunPage:
    page = repository.list_runs(limit=limit, offset=offset)
    return CollectionRunPage(
        items=[CollectionRun.from_domain(run, names) for run in page.items],
        total=page.total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{collection_run_id}",
    summary="Get one collection run",
    responses={
        404: problem_response(404, "No collection run 0193d5c2-… exists."),
        503: DATABASE_UNAVAILABLE_RESPONSE,
    },
)
def get_collection_run(
    collection_run_id: UUID, repository: Repository, names: Names
) -> CollectionRun:
    run = repository.get_run(collection_run_id)
    if run is None:
        raise CollectionRunNotFoundError(f"No collection run {collection_run_id} exists.")
    return CollectionRun.from_domain(run, names)
