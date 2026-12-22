"""The HTTP client every connector builds on. It knows HTTP, not any particular API.

- Timeout on every request.
- Retries only what can recover (connection errors, timeouts, 429, 500, 502, 503, 504), with
  exponential backoff, honouring `Retry-After`. Only idempotent requests (GET) are retried.
- Optional client-side limits: calls spaced out per second, and a budget per minute, hour or day
  that stops calls before the API's own quota would.
- One log line per attempt: method, URL (secrets masked), status or error, duration, attempt
  number and the wait before the next one.
- Failures become typed errors (see `errors.py`), never raw `requests` exceptions.
"""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
from requests.auth import AuthBase

from connector_sdk.errors import (
    InvalidResponseError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from connector_sdk.rate_limit import CallBudget, RateLimiter

# Answers worth asking again: rate limited, or a server failing for a moment. Any other 5xx (501
# Not Implemented, 505...) is the server's lasting answer: it fails at once, without retrying.
TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

# Query parameters whose values never reach a log line.
SECRET_PARAMS = frozenset(
    {"key", "api_key", "apikey", "token", "access_token", "secret", "client_secret", "password",
     "signature", "sig", "auth"}
)  # fmt: skip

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
    # Waits grow as backoff * 2^(attempt - 1): 0.5 s, 1 s, 2 s... or longer if Retry-After says so.
    backoff_seconds: float = 0.5
    # A Retry-After longer than this is not waited for: the call fails now, saying so.
    max_wait_seconds: float = 30


class HttpClient:
    def __init__(  # noqa: PLR0913 - every option is a separate concern of the client
        self,
        *,
        timeout_seconds: float = 10,
        retry: RetryPolicy = RetryPolicy(),
        max_requests_per_second: float | None = None,
        call_budget: CallBudget | None = None,
        auth: AuthBase | None = None,
        user_agent: str = "connector-sdk/1.0",
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """`auth` plugs in any `requests` authentication (API key, bearer token, OAuth...).

        `max_requests_per_second` spaces calls out; `call_budget` stops them once an API's quota
        (per minute, hour, day...) is spent. Every attempt, retries included, counts against both.
        """
        self._timeout_seconds = timeout_seconds
        self._retry = retry
        self._rate_limiter = (
            RateLimiter(max_requests_per_second) if max_requests_per_second else None
        )
        self._call_budget = call_budget
        self._sleep = sleep
        self._session = requests.Session()
        self._session.headers["User-Agent"] = user_agent
        self._session.auth = auth

    def get_json(self, url: str, params: Mapping[str, str | int | float] | None = None) -> Any:
        """GET `url` and return its JSON body, or raise a `ConnectorError` subclass."""
        return self.get_json_response(url, params).body

    def get_json_response(
        self, url: str, params: Mapping[str, str | int | float] | None = None
    ) -> JsonResponse:
        """Like `get_json`, but also keeps the headers and final URL (e.g. for `Link` paging).

        Retries what can recover (connection errors, timeouts, 429, 500, 502, 503, 504), with
        exponential backoff or the wait `Retry-After` asks for. Only GET, safe to repeat, is
        retried. One log line per attempt: URL (secrets masked), status or error, duration, attempt
        number, and the wait before the next one.
        """
        attempts = self._retry.max_retries + 1
        shown_url = _loggable(url, params)
        failure: requests.RequestException | None = None
        for attempt in range(1, attempts + 1):
            if self._call_budget:
                self._call_budget.spend()
            if self._rate_limiter:
                self._rate_limiter.wait()

            started = time.perf_counter()
            response: requests.Response | None = None
            try:
                response = self._session.get(url, params=params, timeout=self._timeout_seconds)
                outcome = str(response.status_code)
            except requests.RequestException as error:
                failure = error
                outcome = _unreachable(error)
            elapsed_ms = round((time.perf_counter() - started) * 1000)

            wait = self._wait_before_retry(attempt, attempts, response)
            then = f", retrying in {wait:g} s" if wait is not None else ""
            logger.info(
                "GET %s → %s in %d ms (attempt %d/%d%s)",
                shown_url, outcome, elapsed_ms, attempt, attempts, then,
            )  # fmt: skip
            if wait is None:
                break
            self._sleep(wait)

        if response is None:
            # requests' own text repeats the full URL, query included, and the connection pool's
            # internals: what failed, and where, is all a reader needs.
            reason = f"Could not reach {urlsplit(url).netloc}: {outcome}"
            if attempt > 1:
                retries = attempt - 1
                reason += f" (after {retries} {'retry' if retries == 1 else 'retries'})"
            raise UpstreamUnavailableError(reason) from failure
        if response.status_code >= 500 or response.status_code in TRANSIENT_STATUS_CODES:  # noqa: PLR2004
            raise UpstreamUnavailableError(_describe(url, response))
        if not response.ok:
            raise UpstreamRejectedError(_describe(url, response))
        try:
            body = response.json()
        except requests.JSONDecodeError as error:
            raise InvalidResponseError(f"{url} did not answer with JSON") from error
        return JsonResponse(body=body, headers=response.headers, url=response.url)

    def _wait_before_retry(
        self, attempt: int, attempts: int, response: requests.Response | None
    ) -> float | None:
        """Seconds to wait before the next attempt, or None when there is none to make."""
        if attempt == attempts:
            return None
        if response is not None and response.status_code not in TRANSIENT_STATUS_CODES:
            return None
        wait = self._retry.backoff_seconds * 2.0 ** (attempt - 1)
        asked = _retry_after(response) if response is not None else None
        if asked is not None:
            if asked > self._retry.max_wait_seconds:
                return None
            wait = max(wait, asked)
        return wait


def _retry_after(response: requests.Response) -> float | None:
    """`Retry-After` in seconds, given as seconds or as an HTTP date."""
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except TypeError, ValueError:
        return None
    return max(0.0, when.timestamp() - time.time())


def _loggable(url: str, params: Mapping[str, str | int | float] | None) -> str:
    """The URL with its query, secret values masked: `?api_key=***&q=lisbon`."""
    prepared = requests.Request("GET", url, params=params).prepare().url or url
    parts = urlsplit(prepared)
    query = [
        (name, "***" if name.lower() in SECRET_PARAMS else value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(parts._replace(query=urlencode(query, safe="*,")))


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
