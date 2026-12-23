"""HTTP hardening that applies to every response, whatever the route.

- Browsers must not guess content types, frame the API or send a referrer from it.
- Every response gets a Content Security Policy. The API's own (JSON, CSV, charts) allows nothing
  to load: a chart (SVG) opened straight in a browser can then never run a script. A page that
  needs more (the Scalar reference) gets its own policy, allowing exactly what it loads.
- Request bodies are small (at most 25 city names): FastAPI's `max_body_size` (see `app.py`)
  counts the bytes received, chunked or not, and stops at the limit. A body *declared* larger is
  refused here at once, as an RFC 9457 problem: FastAPI answers that case in plain text when the
  route never reads the body.
"""

from collections.abc import Mapping
from http import HTTPStatus

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from weather.api.problems import problem_response_for

MAX_BODY_BYTES = 64 * 1024

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
LOCKED_DOWN_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"

TOO_LARGE = f"The request body is larger than {MAX_BODY_BYTES // 1024} KiB."


class SecurityHeaders:
    """The headers above on every response, and the early `413` for a declared length.

    Pure ASGI (Starlette advises against `BaseHTTPMiddleware`: starlette.dev/middleware), so
    `weather.api.app` can wrap it around the whole application, Starlette's
    `ServerErrorMiddleware` included: the `500` answer gets the headers too.

    `page_policies` maps a path to the Content Security Policy of the page it serves.
    """

    def __init__(self, app: ASGIApp, page_policies: Mapping[str, str] | None = None) -> None:
        self.app = app
        self.page_policies = dict(page_policies or {})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        policy = self.page_policies.get(scope["path"], LOCKED_DOWN_CSP)

        async def send_hardened(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(SECURITY_HEADERS)
                headers["Content-Security-Policy"] = policy
            await send(message)

        request = Request(scope)
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            too_large = problem_response_for(
                request, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, TOO_LARGE
            )
            await too_large(scope, receive, send_hardened)
            return
        await self.app(scope, receive, send_hardened)
