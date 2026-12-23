"""HTTP hardening that applies to every response, whatever the route.

- Browsers must not guess content types, frame the API or send a referrer from it.
- Everything but the API reference gets a Content Security Policy that allows nothing to load: a
  chart (SVG) opened straight in a browser can then never run a script. The reference (Scalar)
  loads its own script and styles, so it keeps the browser defaults.
- Request bodies are small (at most 25 city names); anything far larger is refused with `413`:
  at once when `Content-Length` declares it, otherwise as soon as the bytes actually received
  (a chunked body declares no length) pass the limit, so a huge body is never read whole.
"""

from http import HTTPStatus

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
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


class SecurityHeaders:
    """The headers above on every response, and the early `413` for a declared length.

    Pure ASGI, so `weather.api.app` can wrap it around the whole application, Starlette's
    `ServerErrorMiddleware` included: the `500` answer gets the headers too.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        locked_down = not scope["path"].startswith(REFERENCE_PATHS)

        async def send_hardened(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(SECURITY_HEADERS)
                if locked_down:
                    headers["Content-Security-Policy"] = LOCKED_DOWN_CSP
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
