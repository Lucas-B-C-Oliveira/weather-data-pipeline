"""HTTP semantics (RFC 9110) that FastAPI leaves to the application.

- `HEAD` works wherever `GET` does: it is answered as a `GET`, and the server sends the headers
  without the body. A route whose `GET` would spend something (an Open-Meteo call) checks
  `is_head` and answers without doing it (see `routes/cities.py`).
- A request body must be JSON: any other declared type is refused with `415 Unsupported Media
  Type`, instead of a confusing validation error about its content.
"""

from http import HTTPStatus

from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from weather.api.problems import problem_response_for

JSON_MEDIA_TYPES = ("application/json", "application/problem+json")
HEAD = "head_request"


def is_head(request: Request) -> bool:
    """Whether the request was a `HEAD`, answered by a `GET` route."""
    return bool(getattr(request.state, HEAD, False))


class HttpSemanticsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        if scope["method"] == "HEAD":
            # The route sees a GET; `request.state` keeps what it really was.
            scope = {**scope, "method": "GET", "state": {**scope.get("state", {}), HEAD: True}}

        request = Request(scope)
        media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if media_type and _has_body(request) and media_type not in JSON_MEDIA_TYPES:
            response = problem_response_for(
                request,
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                f"The body must be JSON (application/json), not {media_type}.",
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


def _has_body(request: Request) -> bool:
    length = request.headers.get("content-length", "")
    return (length.isdigit() and int(length) > 0) or "transfer-encoding" in request.headers
