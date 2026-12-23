"""Errors as RFC 9457 problem details (`application/problem+json`), for every failure path."""

import logging
import math
from http import HTTPStatus
from typing import Any

from connector_sdk import (
    ConnectorError,
    InvalidRequestError,
    InvalidResponseError,
    QuotaExhaustedError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException
from starlette.routing import Match

from weather.errors import (
    CollectionRunNotFoundError,
    DatabaseUnavailableError,
    RateLimitedError,
    RunOutcomeUnknownError,
    ServiceBusyError,
)

PROBLEM_MEDIA_TYPE = "application/problem+json"

logger = logging.getLogger(__name__)


class InvalidParam(BaseModel):
    location: str = Field(examples=["query.limit"])
    message: str = Field(examples=["Input should be greater than or equal to 1"])


class Problem(BaseModel):
    """An error, described as RFC 9457 problem details."""

    type: str = Field(default="about:blank", description="Always `about:blank`: see `title`.")
    title: str = Field(description="The HTTP status phrase.", examples=["Not Found"])
    status: int = Field(examples=[404])
    detail: str = Field(
        description="What went wrong, for a human.", examples=["No collection run 0193… exists."]
    )
    instance: str = Field(
        description="The path that failed.", examples=["/v1/collection-runs/0193…"]
    )
    invalid_params: list[InvalidParam] | None = Field(
        default=None, description="Only for 422: every invalid field."
    )


def problem_response(
    status: int, detail: str, headers: dict[str, Any] | None = None
) -> dict[str, Any]:
    """An OpenAPI `responses` entry documenting a problem with this status."""
    phrase = HTTPStatus(status).phrase
    return {
        "description": phrase,
        **({"headers": headers} if headers else {}),
        "content": {
            PROBLEM_MEDIA_TYPE: {
                "schema": {"$ref": "#/components/schemas/Problem"},
                "example": {
                    "type": "about:blank",
                    "title": phrase,
                    "status": status,
                    "detail": detail,
                    "instance": "/v1/…",
                },
            }
        },
    }


def install_problem_handlers(app: FastAPI) -> None:
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(CollectionRunNotFoundError, _not_found)
    app.add_exception_handler(RateLimitedError, _rate_limited)
    app.add_exception_handler(ServiceBusyError, _busy)
    app.add_exception_handler(DatabaseUnavailableError, _database_unavailable)
    app.add_exception_handler(RunOutcomeUnknownError, _run_outcome_unknown)
    app.add_exception_handler(ConnectorError, _upstream_error)
    # Starlette runs this one in `ServerErrorMiddleware`, outside every other middleware: see
    # `app.py` for how its answer still gets the security headers and CORS.
    app.add_exception_handler(Exception, _unexpected_error)


def problem_response_for(
    request: Request,
    status: int,
    detail: str,
    invalid_params: list[InvalidParam] | None = None,
) -> JSONResponse:
    problem = Problem(
        title=HTTPStatus(status).phrase,
        status=status,
        detail=detail,
        instance=request.url.path,
        invalid_params=invalid_params,
    )
    return JSONResponse(
        problem.model_dump(exclude_none=True), status_code=status, media_type=PROBLEM_MEDIA_TYPE
    )


async def _http_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)  # noqa: S101 - narrows the type for mypy
    detail = str(error.detail)
    if error.status_code == HTTPStatus.CONTENT_TOO_LARGE:
        # FastAPI's body limit says "Content Too Large": say what the limit is.
        detail = f"The request body is larger than {request.app.max_body_size // 1024} KiB."
    response = problem_response_for(request, error.status_code, detail)
    response.headers.update(error.headers or {})
    if error.status_code == HTTPStatus.METHOD_NOT_ALLOWED:
        # RFC 9110 requires `Allow`. Starlette lists only the first route with this path; this
        # lists every method the path takes.
        response.headers["Allow"] = ", ".join(_allowed_methods(request))
    return response


CANDIDATE_METHODS = ("DELETE", "GET", "PATCH", "POST", "PUT")


def _allowed_methods(request: Request) -> list[str]:
    """Every method the router would fully match for this path, asked one by one."""
    routes = request.app.router.routes
    methods = {
        method
        for method in CANDIDATE_METHODS
        if any(
            route.matches({**request.scope, "method": method})[0] is Match.FULL for route in routes
        )
    }
    if "GET" in methods:
        methods.add("HEAD")  # Answered as a GET (see http_semantics.py).
    return sorted(methods)


async def _validation_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)  # noqa: S101
    if any(item["type"] == "json_invalid" for item in error.errors()):
        # Not JSON at all: a malformed request (400), not well-formed content that is invalid (422).
        return problem_response_for(request, HTTPStatus.BAD_REQUEST, "The body is not valid JSON.")
    invalid_params = [
        InvalidParam(location=".".join(str(part) for part in item["loc"]), message=item["msg"])
        for item in error.errors()
    ]
    return problem_response_for(
        request, HTTPStatus.UNPROCESSABLE_CONTENT, "The request is invalid.", invalid_params
    )


async def _not_found(request: Request, error: Exception) -> JSONResponse:
    return problem_response_for(request, HTTPStatus.NOT_FOUND, str(error))


async def _busy(request: Request, error: Exception) -> JSONResponse:
    """503: the server cannot take it now, and says when to try again (RFC 9110, 15.6.4)."""
    assert isinstance(error, ServiceBusyError)  # noqa: S101
    response = problem_response_for(request, HTTPStatus.SERVICE_UNAVAILABLE, str(error))
    response.headers["Retry-After"] = str(error.retry_after_seconds)
    return response


async def _rate_limited(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RateLimitedError)  # noqa: S101
    response = problem_response_for(request, HTTPStatus.TOO_MANY_REQUESTS, str(error))
    response.headers["Retry-After"] = str(error.retry_after_seconds)
    return response


DATABASE_UNAVAILABLE = "The database is unavailable. Try again shortly."
# Every route that reads or writes the database can answer this.
DATABASE_UNAVAILABLE_RESPONSE = problem_response(503, DATABASE_UNAVAILABLE)


async def _run_outcome_unknown(request: Request, error: Exception) -> JSONResponse:
    """503, but not a plain "try again": the run may be stored. `Location` names where to look
    before collecting again (a second collection would spend Open-Meteo's quota twice)."""
    assert isinstance(error, RunOutcomeUnknownError)  # noqa: S101
    location = f"/v1/collection-runs/{error.run_id}"
    logger.warning("Run %s: stored or not is unknown (COMMIT unconfirmed)", error.run_id)
    response = problem_response_for(
        request,
        HTTPStatus.SERVICE_UNAVAILABLE,
        "The database stopped answering while it confirmed this collection: it may have been "
        f"stored. GET {location} before collecting again.",
    )
    response.headers["Location"] = location
    return response


async def _database_unavailable(request: Request, error: Exception) -> JSONResponse:
    # The driver's text (host, port) is for the log only.
    logger.warning("Database unavailable on %s %s: %s", request.method, request.url.path, error)
    return problem_response_for(request, HTTPStatus.SERVICE_UNAVAILABLE, DATABASE_UNAVAILABLE)


# What the caller is told about an upstream failure: its kind, in fixed words, never the error's
# own text or what the upstream answered (its status and the start of its body go to the log).
UPSTREAM_UNAVAILABLE = "Open-Meteo could not be reached, or is failing. Try again later."
UPSTREAM_DETAILS: tuple[tuple[type[ConnectorError], str], ...] = (
    (UpstreamUnavailableError, UPSTREAM_UNAVAILABLE),
    (UpstreamRejectedError, "Open-Meteo refused the request."),
    (InvalidResponseError, "Open-Meteo answered with data that breaks its contract."),
)
UPSTREAM_FAILED = "Open-Meteo could not be used."


async def _upstream_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ConnectorError)  # noqa: S101
    if isinstance(error, InvalidRequestError):
        # Nothing was sent: this server built a request it should not have. A bug here, so a 500.
        logger.error(
            "Invalid Open-Meteo request on %s %s: %s", request.method, request.url.path, error
        )
        return problem_response_for(
            request, HTTPStatus.INTERNAL_SERVER_ERROR, "Something went wrong on our side."
        )
    logger.warning(
        "Open-Meteo failed on %s %s: %s (status %s, answer %r)",
        request.method,
        request.url.path,
        error,
        error.status,
        error.body_excerpt,
    )
    if isinstance(error, QuotaExhaustedError):
        return _quota_spent(request, error)
    detail = next((text for kind, text in UPSTREAM_DETAILS if isinstance(error, kind)), None)
    # 502: an upstream server failed this request (RFC 9110, section 15.6.3).
    return problem_response_for(request, HTTPStatus.BAD_GATEWAY, detail or UPSTREAM_FAILED)


def _quota_spent(request: Request, error: QuotaExhaustedError) -> JSONResponse:
    """503, not 502: no upstream server answered badly; this server refused to call it until
    Open-Meteo's quota frees, a temporary condition (RFC 9110, sections 15.6.3 and 15.6.4)."""
    # Set by the connector SDK when it knows when the quota frees.
    wait: float | None = getattr(error, "retry_after_seconds", None)
    if wait is None or not math.isfinite(wait):
        detail = "Open-Meteo's call quota for this server is spent. Try again later."
        return problem_response_for(request, HTTPStatus.SERVICE_UNAVAILABLE, detail)
    seconds = max(1, math.ceil(wait))
    detail = f"Open-Meteo's call quota for this server is spent. Try again in {seconds} s."
    response = problem_response_for(request, HTTPStatus.SERVICE_UNAVAILABLE, detail)
    response.headers["Retry-After"] = str(seconds)
    return response


async def _unexpected_error(request: Request, error: Exception) -> JSONResponse:
    # Not logged here: Starlette re-raises the error after this answer is sent, "so the server can
    # log it" (starlette/middleware/errors.py), and uvicorn logs it with its traceback.
    return problem_response_for(
        request, HTTPStatus.INTERNAL_SERVER_ERROR, "Something went wrong on our side."
    )
