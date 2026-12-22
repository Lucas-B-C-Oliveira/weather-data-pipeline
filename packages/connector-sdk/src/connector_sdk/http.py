"""The HTTP client every connector builds on. It knows HTTP, not any particular API.

- Timeout on every request.
- Retries only what can recover (connection errors, timeouts, 429, 5xx), with exponential backoff,
  honouring `Retry-After`. Only idempotent requests (GET) are retried.
- Optional client-side rate limit, so a burst of calls never trips the API's own limit.
- One log line per call: method, URL, status and duration.
- Failures become typed errors (see `errors.py`), never raw `requests` exceptions.
"""

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from requests.auth import AuthBase
from urllib3.util import Retry

from connector_sdk.errors import (
    InvalidResponseError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from connector_sdk.rate_limit import RateLimiter

TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class JsonResponse:
    """A JSON body with what some APIs put beside it: headers (e.g. `Link`) and the final URL."""

    body: Any
    headers: Mapping[str, str]
    url: str


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_retries: int = 3
    # Waits grow as backoff * 2^(attempt - 1): 0.5 s, 1 s, 2 s... unless Retry-After says otherwise.
    backoff_seconds: float = 0.5


class HttpClient:
    def __init__(
        self,
        *,
        timeout_seconds: float = 10,
        retry: RetryPolicy = RetryPolicy(),
        max_requests_per_second: float | None = None,
        auth: AuthBase | None = None,
        user_agent: str = "connector-sdk/1.0",
    ) -> None:
        """`auth` plugs in any `requests` authentication (API key, bearer token, OAuth…)."""
        self._timeout_seconds = timeout_seconds
        self._max_retries = retry.max_retries
        self._rate_limiter = (
            RateLimiter(max_requests_per_second) if max_requests_per_second else None
        )
        self._session = requests.Session()
        self._session.headers["User-Agent"] = user_agent
        self._session.auth = auth
        # `raise_on_status=False` hands back the last response, so its error body can be reported.
        adapter = HTTPAdapter(
            max_retries=Retry(
                total=retry.max_retries,
                backoff_factor=retry.backoff_seconds,
                status_forcelist=TRANSIENT_STATUS_CODES,
                allowed_methods=frozenset({"GET"}),
                respect_retry_after_header=True,
                raise_on_status=False,
            )
        )
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)

    def get_json(self, url: str, params: Mapping[str, str | int | float] | None = None) -> Any:
        """GET `url` and return its JSON body, or raise a `ConnectorError` subclass."""
        return self.get_json_response(url, params).body

    def get_json_response(
        self, url: str, params: Mapping[str, str | int | float] | None = None
    ) -> JsonResponse:
        """Like `get_json`, but also keeps the headers and final URL (e.g. for `Link` paging)."""
        if self._rate_limiter:
            self._rate_limiter.wait()

        started = time.perf_counter()
        try:
            response = self._session.get(url, params=params, timeout=self._timeout_seconds)
        except requests.RequestException as error:
            # requests' own text repeats the full URL, query included, and the connection pool's
            # internals: what failed, and where, is all a reader needs.
            reason = f"Could not reach {urlsplit(url).netloc}: {_unreachable(error)}"
            if self._max_retries:
                reason += f" (after {self._max_retries} retries)"
            # The per-call line, like a success's; raising is how the caller learns it failed.
            logger.info("GET %s failed: %s", url, reason)
            raise UpstreamUnavailableError(reason) from error

        elapsed_ms = round((time.perf_counter() - started) * 1000)
        logger.info("GET %s → %s in %d ms", response.url, response.status_code, elapsed_ms)

        if response.status_code in TRANSIENT_STATUS_CODES:
            raise UpstreamUnavailableError(_describe(url, response))
        if not response.ok:
            raise UpstreamRejectedError(_describe(url, response))
        try:
            body = response.json()
        except requests.JSONDecodeError as error:
            raise InvalidResponseError(f"{url} did not answer with JSON") from error
        return JsonResponse(body=body, headers=response.headers, url=response.url)


def _unreachable(error: requests.RequestException) -> str:
    """What kept the request from an answer, in a few words."""
    match error:
        case requests.exceptions.ProxyError():
            return "the proxy refused the connection"
        case requests.exceptions.SSLError():
            return "the TLS handshake failed"
        case requests.Timeout():
            return "timed out"
        case requests.ConnectionError():
            return "connection failed"
        case _:
            return type(error).__name__


def _describe(url: str, response: requests.Response) -> str:
    return f"{url} answered {response.status_code}: {response.text[:200]}"
