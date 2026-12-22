"""HTTP hardening that applies to every response, whatever the route.

- Browsers must not guess content types, frame the API or send a referrer from it.
- Everything but the API reference gets a Content Security Policy that allows nothing to load: a
  chart (SVG) opened straight in a browser can then never run a script. The reference (Scalar)
  loads its own script and styles, so it keeps the browser defaults.
- Request bodies are small (at most 25 city names); anything far larger is refused with `413`:
  at once when `Content-Length` declares it, otherwise as soon as the bytes actually received
  (a chunked body declares no length) pass the limit, so a huge body is never read whole.
"""

from collections.abc import Awaitable, Callable
from http import HTTPStatus

from fastapi import FastAPI, Request, Response
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from weather.api.problems import problem_response_for

MAX_BODY_BYTES = 64 * 1024

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
LOCKED_DOWN_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
REFERENCE_PATHS = ("/docs",)


TOO_LARGE = f"The request body is larger than {MAX_BODY_BYTES // 1024} KiB."


class BodySizeLimit:
    """Counts the body's bytes as they arrive and stops past the limit, whatever was declared.

    The route reading the body gets an `HTTPException(413)`, which the problem handlers turn into
    an RFC 9457 answer; the rest of the body is never read.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_BODY_BYTES:
                    raise HTTPException(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, TOO_LARGE)
            return message

        await self.app(scope, counted, send)


def install_security(app: FastAPI) -> None:
    app.add_middleware(BodySizeLimit)

    @app.middleware("http")
    async def harden(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            response: Response = problem_response_for(
                request, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, TOO_LARGE
            )
        else:
            response = await call_next(request)

        response.headers.update(SECURITY_HEADERS)
        if not request.url.path.startswith(REFERENCE_PATHS):
            response.headers["Content-Security-Policy"] = LOCKED_DOWN_CSP
        return response
