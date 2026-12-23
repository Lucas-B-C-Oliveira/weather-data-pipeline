"""OAuth 2.0 (RFC 6749) for `HttpClient(auth=...)`: client credentials and refresh token grants.

- The access token is kept in memory and reused until `expiry_skew_seconds` before it expires, or
  until half its lifetime has passed if it lives less than twice that.
- Only Bearer tokens (RFC 6750) are used: any other `token_type` is refused (RFC 6749 §7.1).
- After a 401, `HttpClient` asks for a new token and repeats the request once, as one more attempt
  that its limits count and its log shows; a second 401 is the API's real answer.
- A refresh token the server rotates (a new one in the token response) replaces the old one.
- Every token request gets a log line, failed or not; token requests go to the authorization
  server, so the API's rate limit and call budget do not count them. Made inside an `HttpClient`
  call, a token request, and the wait for another thread's, end at that call's deadline.
- Secrets (client secret, access and refresh tokens) never reach logs, error messages or reprs.
"""

import logging
import math
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote_plus

import requests
from requests import PreparedRequest
from requests.auth import AuthBase, HTTPBasicAuth

from connector_sdk.errors import (
    ConnectorError,
    InvalidResponseError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from connector_sdk.http import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    TRANSIENT_STATUS_CODES,
    location,
    parse_json,
    read_body,
)
from connector_sdk.transport import time_left, watched_session

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OAuth2Client:
    """The connector as an OAuth client: where it asks for tokens, and how it proves who it is."""

    token_url: str
    client_id: str
    client_secret: str = field(repr=False)
    # Credentials go as HTTP Basic (the RFC's default) unless the server only reads them from the
    # form body.
    credentials_in_body: bool = False
    # As in `HttpClient`: the wait for the answer, and for the connection.
    timeout_seconds: float = 10
    connect_timeout_seconds: float = DEFAULT_CONNECT_TIMEOUT_SECONDS
    # A token answer is a few hundred bytes; anything past this, decoded, is refused.
    max_response_bytes: int = 64 * 1024


class _OAuth2(AuthBase, ABC):
    def __init__(
        self,
        client: OAuth2Client,
        *,
        expiry_skew_seconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._expiry_skew_seconds = expiry_skew_seconds
        self._clock = clock
        # Its connections are known to the calling request's watchdog: a token endpoint that
        # stalls is cut at that call's deadline too.
        self._session = watched_session()
        self._token: str | None = None
        # When to get a new token; None: the server gave no lifetime, so it lasts until a 401.
        self._renew_at: float | None = None
        # One renewal at a time: threads sharing a client must not stampede the token endpoint.
        self._lock = threading.Lock()

    def __call__(self, request: PreparedRequest) -> PreparedRequest:
        request.headers["Authorization"] = f"Bearer {self._valid_token()}"
        return request

    def renew(self, rejected: PreparedRequest) -> None:
        """`HttpClient` calls this after a 401: the next request gets a new token, unless another
        thread already replaced the one `rejected` carried."""
        used = (rejected.headers.get("Authorization") or "").removeprefix("Bearer ")
        self._valid_token(rejected=used)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self._client!r})"

    def close(self) -> None:
        """Close the token endpoint's pooled connections. `HttpClient.close()` leaves the auth to
        whoever made it, since one auth may serve several clients."""
        self._session.close()

    @abstractmethod
    def _grant(self) -> dict[str, str]:
        """The grant's own form fields."""

    def _accept(self, body: dict[str, Any]) -> None:
        """Hook for what a grant keeps from a successful token response."""

    def _valid_token(self, rejected: str | None = None) -> str:
        # Inside an `HttpClient` call, waiting for another thread's renewal is bounded by that
        # call's deadline, like everything else it does.
        left = time_left()
        if not self._lock.acquire(timeout=-1 if left is None else max(0.0, left)):
            raise UpstreamUnavailableError(
                f"No access token from {location(self._client.token_url)} before the deadline"
            )
        try:
            if self._token is None or self._token == rejected or self._expiring():
                self._token, self._renew_at = self._fetch_token()
            return self._token
        finally:
            self._lock.release()

    def _expiring(self) -> bool:
        return self._renew_at is not None and self._clock() >= self._renew_at

    def _fetch_token(self) -> tuple[str, float | None]:
        """A new access token and when to renew it, or a `ConnectorError`. Logged either way."""
        started = time.perf_counter()
        try:
            token, lifetime, requested_at = self._request_token()
        except ConnectorError as error:
            logger.warning(
                "POST %s → %s in %d ms (OAuth token request)",
                location(self._client.token_url), error, _ms_since(started),
            )  # fmt: skip
            raise
        logger.info(
            "POST %s → access token in %d ms, expires in %s (OAuth token request)",
            location(self._client.token_url), _ms_since(started),
            "an unknown time" if lifetime is None else f"{lifetime:g} s",
        )  # fmt: skip
        if lifetime is None:
            return token, None
        # Renew `expiry_skew_seconds` early, but a short-lived token is still used for half its life
        # rather than fetched anew for every request.
        return token, requested_at + max(lifetime - self._expiry_skew_seconds, lifetime / 2)

    def _request_token(self) -> tuple[str, float | None, float]:
        client = self._client
        form = self._grant()
        auth = None
        if client.credentials_in_body:
            form |= {"client_id": client.client_id, "client_secret": client.client_secret}
        else:
            # RFC 6749 §2.3.1: both are form-urlencoded before going into HTTP Basic, so a ':' or
            # a non-ASCII character in them reaches the server intact.
            auth = HTTPBasicAuth(quote_plus(client.client_id), quote_plus(client.client_secret))

        where = f"Token endpoint {location(client.token_url)}"
        requested_at = self._clock()
        try:
            response = self._session.post(
                client.token_url,
                data=form,
                auth=auth,
                headers={"Accept": "application/json"},
                timeout=_within_deadline(client.connect_timeout_seconds, client.timeout_seconds),
                stream=True,
                # A token endpoint has no reason to redirect, and a 307 would resend the form,
                # client secret included, wherever it pointed.
                allow_redirects=False,
            )
            # Read through the same capped loop as `HttpClient`: a small gzip must not decode to
            # gigabytes here either, and the calling request's deadline holds between chunks.
            with response:
                content = read_body(response, client.max_response_bytes, where, _check_deadline)
        except requests.RequestException as error:
            # The exception's text is left out: only its kind, never anything from the request.
            raise UpstreamUnavailableError(
                f"Could not reach the token endpoint {location(client.token_url)}: "
                f"{type(error).__name__}"
            ) from None

        status = response.status_code
        if 300 <= status < 400:  # noqa: PLR2004
            raise UpstreamRejectedError(f"{where} answered {status}: a redirect, not followed")
        if status >= 500 or status in TRANSIENT_STATUS_CODES:  # noqa: PLR2004
            raise UpstreamUnavailableError(f"{where} answered {status}", status=status)
        if not response.ok:
            # Only the RFC's error code: the body or its description could echo a credential.
            raise UpstreamRejectedError(
                f"{where} answered {status}: {_error_code(content)}", status=status
            )
        try:
            body = parse_json(content)
        except ValueError:
            raise InvalidResponseError(f"{where} did not answer with JSON", status=status) from None
        if not isinstance(body, dict):
            raise InvalidResponseError(f"{where} answered without an access_token", status=status)
        token = body.get("access_token")
        if not isinstance(token, str) or not token:
            raise InvalidResponseError(f"{where} answered without an access_token", status=status)
        # RFC 6749 §7.1: "The client MUST NOT use an access token if it does not understand the
        # token type"; §5.1: the value is case insensitive. This client sends Bearer (RFC 6750).
        token_type = body.get("token_type")
        if not isinstance(token_type, str) or token_type.lower() != "bearer":
            raise InvalidResponseError(
                f"{where} answered a token of type {_token_type(token_type)}, not Bearer",
                status=status,
            )
        lifetime = _lifetime(body.get("expires_in"), where)

        self._accept(body)
        return token, lifetime, requested_at


class ClientCredentialsAuth(_OAuth2):
    """Client credentials grant: a service acting on its own behalf, no user involved."""

    def __init__(
        self,
        client: OAuth2Client,
        *,
        scope: str | None = None,
        expiry_skew_seconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(client, expiry_skew_seconds=expiry_skew_seconds, clock=clock)
        self._scope = scope

    def _grant(self) -> dict[str, str]:
        grant = {"grant_type": "client_credentials"}
        if self._scope:
            grant["scope"] = self._scope
        return grant


class RefreshTokenAuth(_OAuth2):
    """Refresh token grant: acting for a user who authorised the connector once."""

    def __init__(
        self,
        client: OAuth2Client,
        *,
        refresh_token: str,
        on_refresh_token: Callable[[str], None] | None = None,
        expiry_skew_seconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`on_refresh_token` receives a rotated refresh token, to persist it: once rotated, the
        old one usually stops working, and the next run would fail without the new one."""
        super().__init__(client, expiry_skew_seconds=expiry_skew_seconds, clock=clock)
        self._refresh_token = refresh_token
        self._on_refresh_token = on_refresh_token

    def _grant(self) -> dict[str, str]:
        return {"grant_type": "refresh_token", "refresh_token": self._refresh_token}

    def _accept(self, body: dict[str, Any]) -> None:
        rotated = body.get("refresh_token")
        if isinstance(rotated, str) and rotated and rotated != self._refresh_token:
            self._refresh_token = rotated
            logger.info("Refresh token rotated by %s", location(self._client.token_url))
            if self._on_refresh_token:
                self._on_refresh_token(rotated)


def _error_code(content: bytes) -> str:
    try:
        body = parse_json(content)
    except ValueError:
        return "no error code"
    code = body.get("error") if isinstance(body, dict) else None
    return code if isinstance(code, str) and code.isidentifier() else "no error code"


def _lifetime(expires_in: Any, where: str) -> float | None:
    """`expires_in` in seconds (RFC 6749 §5.1); None when the server gives none."""
    if expires_in is None:
        return None
    if isinstance(expires_in, bool):
        raise InvalidResponseError(f"{where} answered an invalid expires_in")
    try:
        # Some servers send the lifetime as a string ("3600").
        lifetime = float(expires_in)
    except TypeError, ValueError:
        raise InvalidResponseError(f"{where} answered an invalid expires_in") from None
    if not math.isfinite(lifetime) or lifetime < 0:
        raise InvalidResponseError(f"{where} answered an invalid expires_in")
    return lifetime


def _token_type(value: Any) -> str:
    """The type the server named, only if it reads as a short word: it is echoed in a message."""
    if isinstance(value, str) and value.isidentifier() and len(value) <= 20:  # noqa: PLR2004
        return repr(value)
    return "none" if value is None else "an unreadable one"


def _ms_since(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def _within_deadline(connect: float, read: float) -> tuple[float, float]:
    """The token request's timeouts, cut to the calling request's deadline when there is one."""
    left = time_left()
    if left is None:
        return connect, read
    left = max(0.001, left)
    return min(connect, left), min(read, left)


def _check_deadline() -> None:
    """Between chunks of a token answer: past the calling request's deadline, stop."""
    left = time_left()
    if left is not None and left <= 0:
        raise UpstreamUnavailableError("No access token before the deadline")
