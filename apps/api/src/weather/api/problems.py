"""Errors as RFC 9457 problem details (`application/problem+json`), for every failure path."""

import logging
from http import HTTPStatus
from typing import Any

from connector_sdk import ConnectorError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException
from starlette.routing import Match

from weather.errors import CollectionRunNotFoundError, RateLimitedError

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
    app.add_exception_handler(ConnectorError, _upstream_error)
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
    response = problem_response_for(request, error.status_code, str(error.detail))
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


async def _rate_limited(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RateLimitedError)  # noqa: S101
    response = problem_response_for(request, HTTPStatus.TOO_MANY_REQUESTS, str(error))
    response.headers["Retry-After"] = str(error.retry_after_seconds)
    return response


async def _upstream_error(request: Request, error: Exception) -> JSONResponse:
    logger.warning("Upstream API failed: %s", error)
    return problem_response_for(request, HTTPStatus.BAD_GATEWAY, f"An upstream API failed: {error}")


async def _unexpected_error(request: Request, error: Exception) -> JSONResponse:
    logger.exception("Unexpected error on %s", request.url.path, exc_info=error)
    return problem_response_for(
        request, HTTPStatus.INTERNAL_SERVER_ERROR, "Something went wrong on our side."
    )
