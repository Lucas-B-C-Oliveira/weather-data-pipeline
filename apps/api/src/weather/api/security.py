"""HTTP hardening that applies to every response, whatever the route.

- Browsers must not guess content types, frame the API or send a referrer from it.
- Everything but the API reference gets a Content Security Policy that allows nothing to load: a
  chart (SVG) opened straight in a browser can then never run a script. The reference (Scalar)
  loads its own script and styles, so it keeps the browser defaults.
- Request bodies are small (at most 25 city names); anything far larger is refused before it is
  read, so a huge body cannot tie up the server.
"""

from collections.abc import Awaitable, Callable
from http import HTTPStatus

from fastapi import FastAPI, Request, Response

from weather.api.problems import problem_response_for

MAX_BODY_BYTES = 64 * 1024

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
LOCKED_DOWN_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
REFERENCE_PATHS = ("/docs",)


def install_security(app: FastAPI) -> None:
    @app.middleware("http")
    async def harden(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            response: Response = problem_response_for(
                request,
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                f"The request body is larger than {MAX_BODY_BYTES // 1024} KiB.",
            )
        else:
            response = await call_next(request)

        response.headers.update(SECURITY_HEADERS)
        if not request.url.path.startswith(REFERENCE_PATHS):
            response.headers["Content-Security-Policy"] = LOCKED_DOWN_CSP
        return response
