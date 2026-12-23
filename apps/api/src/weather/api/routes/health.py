"""Readiness, for Docker health checks and load balancers."""

from fastapi import APIRouter, HTTPException, status

from weather.api.dependencies import Repository
from weather.api.problems import problem_response
from weather.api.schemas import Health
from weather.errors import DatabaseUnavailableError

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    summary="Check the API and its database",
    responses={503: problem_response(503, "The database is unreachable.")},
)
def health(repository: Repository) -> Health:
    try:
        repository.ping()
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The database is unreachable."
        ) from error
    return Health(status="ok", database="ok")
