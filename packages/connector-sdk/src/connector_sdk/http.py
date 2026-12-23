"""The HTTP client every connector builds on. It knows HTTP, not any particular API.

- Timeout on every request.
- Retries only what can recover (connection errors, timeouts, 429, 500, 502, 503, 504), with
  exponential backoff, honouring `Retry-After`. Only idempotent requests (GET) are retried.
- Optional client-side limits: calls spaced out per second, and a budget per minute, hour or day
  that stops calls before the API's own quota would. A call may weigh more than one.
- An auth that can renew its credential (`RenewableAuth`, such as OAuth) gets one more attempt
  after a 401, made like any other: counted by both limits and logged.
- One log line per attempt: method, URL (secrets masked), status or error, duration, attempt
  number and the wait before the next one.
- Failures become typed errors (see `errors.py`), never raw `requests` exceptions. Their text names
  at most the host and path, never the query or credentials, and never repeats the API's answer.
"""

import logging
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from typing import Any, Protocol, runtime_checkable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
from requests.auth import AuthBase

from connector_sdk.errors import (
    BODY_EXCERPT_CHARS,
    InvalidRequestError,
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

# The request itself is wrong: sending it again cannot help.
# https://requests.readthedocs.io/en/latest/api/#exceptions
_UNSENDABLE = (
    requests.exceptions.MissingSchema,
    requests.exceptions.InvalidSchema,
    requests.exceptions.InvalidURL,
    requests.exceptions.InvalidHeader,
    requests.exceptions.URLRequired,
)

type Params = Mapping[str, str | int | float]

logger = logging.getLogger(__name__)


@runtime_checkable
class RenewableAuth(Protocol):
    """An auth whose credential the API can reject (401) and that can get a new one."""

    def renew(self, rejected: requests.PreparedRequest) -> None:
        """Make the next request carry a new credential, unless `rejected` already had an older
        one than the current. Raises a `ConnectorError` if no new credential can be had."""
        ...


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
        (per minute, hour, day...) is spent. Every attempt, retries and the repeat after a 401
        included, counts against both.
        """
        self._timeout_seconds = timeout_seconds
        self._retry = retry
        self._rate_limiter = (
            RateLimiter(max_requests_per_second) if max_requests_per_second else None
        )
        self._call_budget = call_budget
        self._auth = auth
        self._sleep = sleep
        self._session = requests.Session()
        self._session.headers["User-Agent"] = user_agent
        self._session.auth = auth

    def get_json(self, url: str, params: Params | None = None, *, weight: float = 1.0) -> Any:
        """GET `url` and return its JSON body, or raise a `ConnectorError` subclass."""
        return self.get_json_response(url, params, weight=weight).body

    def get_json_response(
        self, url: str, params: Params | None = None, *, weight: float = 1.0
    ) -> JsonResponse:
        """Like `get_json`, but also keeps the headers and final URL (e.g. for `Link` paging).

        Retries what can recover (connection errors, timeouts, 429, 500, 502, 503, 504), with
        exponential backoff or the wait `Retry-After` asks for. Only GET, safe to repeat, is
        retried. `weight` is what one attempt costs against `call_budget`, for APIs that count a
        big request as several calls. Every attempt is charged: whether an API counts a failed
        one varies, and counting it errs on the safe side. One log line per attempt: URL (secrets
        masked), status or error, duration, attempt number, and the wait before the next one.
        """
        if not (math.isfinite(weight) and weight > 0):
            raise ValueError("weight must be a positive number")
        where, shown_url = _check(url, params)
        attempts = self._retry.max_retries + 1
        attempt = 0
        renewed = False
        while True:
            attempt += 1
            if self._call_budget:
                self._call_budget.spend(weight)
            if self._rate_limiter:
                self._rate_limiter.wait()

            response, outcome, elapsed_ms = self._attempt(url, params, where)

            renewing = not renewed and self._may_renew(response)
            if renewing:
                renewed = True
                attempts += 1
                wait: float | None = 0
                then = ", credential rejected: renewing it and retrying"
            else:
                wait = self._wait_before_retry(attempt, attempts, response)
                then = f", retrying in {wait:g} s" if wait is not None else ""
            logger.info(
                "GET %s → %s in %d ms (attempt %d/%d%s)",
                shown_url, outcome, elapsed_ms, attempt, attempts, then,
            )  # fmt: skip
            if wait is None:
                break
            if renewing and response is not None:
                self._renew(response)
            else:
                self._sleep(wait)

        return _result(where, response, outcome, retries=attempt - 1)

    def _attempt(
        self, url: str, params: Params | None, where: str
    ) -> tuple[requests.Response | None, str, int]:
        """One request: its response (None if none came), the outcome in a few words, and ms."""
        started = time.perf_counter()
        response: requests.Response | None = None
        try:
            response = self._session.get(url, params=params, timeout=self._timeout_seconds)
            outcome = str(response.status_code)
        except _UNSENDABLE as error:
            raise InvalidRequestError(
                f"Could not send a request to {where}: {type(error).__name__}"
            ) from None
        except requests.RequestException as error:
            outcome = _unreachable(error)
        return response, outcome, round((time.perf_counter() - started) * 1000)

    def _may_renew(self, response: requests.Response | None) -> bool:
        return (
            response is not None
            and response.status_code == HTTPStatus.UNAUTHORIZED
            and isinstance(self._auth, RenewableAuth)
        )

    def _renew(self, response: requests.Response) -> None:
        if isinstance(self._auth, RenewableAuth):
            self._auth.renew(response.request)

    def _wait_before_retry(
        self, attempt: int, attempts: int, response: requests.Response | None
    ) -> float | None:
        """Seconds to wait before the next attempt, or None when there is none to make."""
        if attempt >= attempts:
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


def _result(
    where: str, response: requests.Response | None, outcome: str, retries: int
) -> JsonResponse:
    """The JSON the last attempt brought, or the typed error for what went wrong."""
    after = _after(retries)
    if response is None:
        # requests' own text repeats the full URL, query included, and the connection pool's
        # internals: what failed, and which host, is all a reader needs.
        host = where.split("/", 1)[0]
        raise UpstreamUnavailableError(f"Could not reach {host}: {outcome}{after}")
    status = response.status_code
    excerpt = response.text[:BODY_EXCERPT_CHARS]
    if status >= 500 or status in TRANSIENT_STATUS_CODES:  # noqa: PLR2004
        raise UpstreamUnavailableError(
            f"{where} answered {_status(status)}{after}", status=status, body_excerpt=excerpt
        )
    if not response.ok:
        raise UpstreamRejectedError(
            f"{where} answered {_status(status)}", status=status, body_excerpt=excerpt
        )
    try:
        body = response.json()
    except requests.JSONDecodeError:
        raise InvalidResponseError(
            f"{where} did not answer with JSON", status=status, body_excerpt=excerpt
        ) from None
    return JsonResponse(body=body, headers=response.headers, url=response.url)


def location(url: str) -> str:
    """Where a URL points, safe to show anyone: host, port and path; no credentials, no query."""
    parts = urlsplit(url)
    host = parts.hostname or "an unknown host"
    port = f":{parts.port}" if parts.port else ""
    return f"{host}{port}{parts.path}"


def _check(url: str, params: Params | None) -> tuple[str, str]:
    """The URL's safe location and its loggable form, or `InvalidRequestError` if it is not a URL
    a GET can be sent to."""
    try:
        prepared = requests.Request("GET", url, params=params).prepare().url or url
        scheme = urlsplit(prepared).scheme
    except (requests.RequestException, ValueError) as error:
        raise InvalidRequestError(
            f"Not a URL a request can go to: {type(error).__name__}"
        ) from None
    if scheme not in {"http", "https"}:
        raise InvalidRequestError(f"Not a URL a request can go to: unsupported scheme {scheme!r}")
    return location(prepared), _loggable(prepared)


def _loggable(prepared_url: str) -> str:
    """The URL with its query, secret values masked and credentials dropped:
    `https://api.example.com/v1?api_key=***&q=lisbon`."""
    parts = urlsplit(prepared_url)
    host = parts.hostname or ""
    netloc = f"{host}:{parts.port}" if parts.port else host
    query = [
        (name, "***" if name.lower() in SECRET_PARAMS else value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(parts._replace(netloc=netloc, query=urlencode(query, safe="*,"), fragment=""))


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


def _status(code: int) -> str:
    """`503 (Service Unavailable)`: the standard phrase, never the server's own reason text."""
    try:
        return f"{code} ({HTTPStatus(code).phrase})"
    except ValueError:
        return str(code)


def _after(retries: int) -> str:
    if retries == 0:
        return ""
    return f" (after {retries} {'retry' if retries == 1 else 'retries'})"
