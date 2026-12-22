"""OAuth 2.0 (RFC 6749) for `HttpClient(auth=...)`: client credentials and refresh token grants.

- The access token is cached in memory and renewed `expiry_skew_seconds` before it expires.
- A 401 renews it and repeats the request once; a second 401 is the API's real answer.
- A refresh token the server rotates (a new one in the token response) replaces the old one.
- Secrets (client secret, access and refresh tokens) never reach logs, error messages or reprs.
"""

import logging
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

import requests
from requests import PreparedRequest, Response
from requests.auth import AuthBase, HTTPBasicAuth

from connector_sdk.errors import (
    InvalidResponseError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from connector_sdk.http import TRANSIENT_STATUS_CODES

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
    timeout_seconds: float = 10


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
        self._session = requests.Session()
        self._token: str | None = None
        # None: the server gave no lifetime, so the token lasts until a 401.
        self._expires_at: float | None = None
        # One renewal at a time: threads sharing a client must not stampede the token endpoint.
        self._lock = threading.Lock()

    def __call__(self, request: PreparedRequest) -> PreparedRequest:
        request.headers["Authorization"] = f"Bearer {self._valid_token()}"
        request.hooks["response"].append(self._retry_once_on_401)
        return request

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self._client!r})"

    @abstractmethod
    def _grant(self) -> dict[str, str]:
        """The grant's own form fields."""

    def _accept(self, body: dict[str, Any]) -> None:
        """Hook for what a grant keeps from a successful token response."""

    def _valid_token(self, rejected: str | None = None) -> str:
        with self._lock:
            if self._token is None or self._token == rejected or self._expiring():
                self._token, self._expires_at = self._fetch_token()
            return self._token

    def _expiring(self) -> bool:
        return (
            self._expires_at is not None
            and self._clock() >= self._expires_at - self._expiry_skew_seconds
        )

    def _retry_once_on_401(self, response: Response, **send_options: Any) -> Response:
        if response.status_code != HTTPStatus.UNAUTHORIZED:
            return response
        used = (response.request.headers.get("Authorization") or "").removeprefix("Bearer ")
        retry = response.request.copy()
        retry.headers["Authorization"] = f"Bearer {self._valid_token(rejected=used)}"
        # The copy shares the hooks dict; a new one without this hook is what makes it "once".
        retry.hooks = {
            event: [hook for hook in hooks if hook != self._retry_once_on_401]
            for event, hooks in response.request.hooks.items()
        }
        logger.info("Access token rejected (401); retrying once with a new one")
        response.close()
        retried: Response = response.connection.send(retry, **send_options)
        retried.history.append(response)
        retried.request = retry
        return retried

    def _fetch_token(self) -> tuple[str, float | None]:
        client = self._client
        form = self._grant()
        auth = None
        if client.credentials_in_body:
            form |= {"client_id": client.client_id, "client_secret": client.client_secret}
        else:
            auth = HTTPBasicAuth(client.client_id, client.client_secret)

        requested_at = self._clock()
        try:
            response = self._session.post(
                client.token_url,
                data=form,
                auth=auth,
                headers={"Accept": "application/json"},
                timeout=client.timeout_seconds,
            )
        except requests.RequestException as error:
            # The exception's text is left out: only its kind, never anything from the request.
            raise UpstreamUnavailableError(
                f"Could not reach the token endpoint {client.token_url}: {type(error).__name__}"
            ) from None

        where = f"Token endpoint {client.token_url}"
        if response.status_code in TRANSIENT_STATUS_CODES:
            raise UpstreamUnavailableError(f"{where} answered {response.status_code}")
        if not response.ok:
            # Only the RFC's error code: the body or its description could echo a credential.
            raise UpstreamRejectedError(
                f"{where} answered {response.status_code}: {_error_code(response)}"
            )
        try:
            body = response.json()
        except requests.JSONDecodeError:
            raise InvalidResponseError(f"{where} did not answer with JSON") from None
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise InvalidResponseError(f"{where} answered without an access_token")
        expires_at = _expires_at(body.get("expires_in"), requested_at, where)

        self._accept(body)
        logger.info(
            "Fetched an OAuth access token from %s (expires in %s s)",
            client.token_url,
            body.get("expires_in", "?"),
        )
        return token, expires_at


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
            logger.info("Refresh token rotated by %s", self._client.token_url)
            if self._on_refresh_token:
                self._on_refresh_token(rotated)


def _error_code(response: Response) -> str:
    try:
        body = response.json()
    except requests.JSONDecodeError:
        return "no error code"
    code = body.get("error") if isinstance(body, dict) else None
    return code if isinstance(code, str) and code.isidentifier() else "no error code"


def _expires_at(expires_in: Any, requested_at: float, where: str) -> float | None:
    if expires_in is None:
        return None
    try:
        # Some servers send the lifetime as a string ("3600").
        return requested_at + float(expires_in)
    except TypeError, ValueError:
        raise InvalidResponseError(f"{where} answered an invalid expires_in") from None
