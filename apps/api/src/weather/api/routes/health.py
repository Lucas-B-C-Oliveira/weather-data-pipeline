"""Readiness, for Docker health checks and load balancers."""

from fastapi import APIRouter

from weather.api.dependencies import Repository
from weather.api.problems import DATABASE_UNAVAILABLE_RESPONSE
from weather.api.schemas import Health

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    summary="Check the API and its database",
    responses={503: DATABASE_UNAVAILABLE_RESPONSE},
)
def health(repository: Repository) -> Health:
    """`200` when the database answers; a `503` problem when it cannot be reached."""
    repository.ping()
    return Health(status="ok", database="ok")
