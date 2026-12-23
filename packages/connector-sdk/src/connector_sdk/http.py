"""The HTTP client every connector builds on. It knows HTTP, not any particular API.

- Two timeouts on every request: to connect, and to wait for the answer.
- Retries only what can recover (connection errors, timeouts, 429, 500, 502, 503, 504), with
  exponential backoff and optional jitter, honouring `Retry-After`. Only idempotent requests (GET)
  are retried. A 429 that still stands after them is a spent quota (`QuotaExhaustedError`) when
  it says when to come back (`Retry-After`), or, if the policy says so, when it does not.
- One `requests.Session` per client, its connection pool sized by `pool_maxsize`, optionally at
  most `max_concurrent_requests` in flight; `close()` or `with` releases its connections.
- Optional client-side limits: calls spaced out per second, and a budget per minute, hour or day
  that stops calls before the API's own quota would. A call may weigh more than one.
- An auth that can renew its credential (`RenewableAuth`, such as OAuth) gets one more attempt
  after a 401, made like any other: counted by both limits and logged.
- One log line per attempt: method, URL (secrets masked), status or error, duration, attempt
  number and the wait before the next one.
- Failures become typed errors (see `errors.py`), never raw `requests` exceptions. Their text names
  at most the host and path, never the query or credentials. Of the API's answer it repeats only
  the reason a connector's `error_reason` reads from it, when that is short, one line, and echoes
  nothing of the request's query.
"""

import logging
import math
import random
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from types import TracebackType
from typing import Any, Protocol, Self, runtime_checkable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter
from requests.auth import AuthBase

from connector_sdk.errors import (
    BODY_EXCERPT_CHARS,
    InvalidRequestError,
    InvalidResponseError,
    QuotaExhaustedError,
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

# requests' advice: "set connect timeouts to slightly larger than a multiple of 3, which is the
# default TCP packet retransmission window"
# (https://requests.readthedocs.io/en/latest/user/advanced/#timeouts).
DEFAULT_CONNECT_TIMEOUT_SECONDS = 3.05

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

# Reads an API's own explanation from a failed response (e.g. Open-Meteo's `reason`); None if none.
type ErrorReason = Callable[[requests.Response], str | None]

# The longest reason an error message repeats: a sentence, not a payload.
MAX_REASON_CHARS = 120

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
    # Up to this many seconds, at random, added to every wait, so clients that failed together do
    # not all come back at the same instant.
    jitter_seconds: float = 0
    # A 429 without Retry-After: retried with backoff (True), or taken as a spent quota at once
    # (False), for an API that answers 429 for an hourly or daily limit without saying when.
    retry_429_without_retry_after: bool = True


class HttpClient:
    def __init__(  # noqa: PLR0913 - every option is a separate concern of the client
        self,
        *,
        timeout_seconds: float = 10,
        connect_timeout_seconds: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
        retry: RetryPolicy = RetryPolicy(),
        max_requests_per_second: float | None = None,
        call_budget: CallBudget | None = None,
        auth: AuthBase | None = None,
        user_agent: str = "connector-sdk/1.0",
        pool_maxsize: int = 10,
        max_concurrent_requests: int | None = None,
        error_reason: ErrorReason | None = None,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[float, float], float] = random.uniform,
    ) -> None:
        """`auth` plugs in any `requests` authentication (API key, bearer token, OAuth...).

        `timeout_seconds` is how long the server may take to answer once connected (requests'
        read timeout: the wait between bytes, in practice before the first one);
        `connect_timeout_seconds` how long to wait for the connection itself. Neither is a limit
        on the whole call: retries, waits between them and the rate limiter add to it.

        `max_requests_per_second` spaces calls out; `call_budget` stops them once an API's quota
        (per minute, hour, day...) is spent. Every attempt, retries and the repeat after a 401
        included, counts against both.

        `pool_maxsize` is how many connections per host the client keeps open for reuse (requests'
        own default, 10); size it to the threads that share the client, or connections past it are
        opened and thrown away. `max_concurrent_requests` caps the requests in flight at once, for
        APIs that refuse more. `error_reason` reads the API's own explanation from a failed answer.
        """
        if timeout_seconds <= 0 or connect_timeout_seconds <= 0:
            raise ValueError("timeouts must be positive")
        if pool_maxsize < 1:
            raise ValueError("pool_maxsize must be at least 1")
        if max_concurrent_requests is not None and max_concurrent_requests < 1:
            raise ValueError("max_concurrent_requests must be at least 1")
        # requests takes (connect, read) as a tuple.
        self._timeout = (connect_timeout_seconds, timeout_seconds)
        self._retry = retry
        self._rate_limiter = (
            RateLimiter(max_requests_per_second) if max_requests_per_second else None
        )
        self._call_budget = call_budget
        self._auth = auth
        self._error_reason = error_reason
        self._sleep = sleep
        self._jitter = jitter
        self._in_flight = (
            threading.BoundedSemaphore(max_concurrent_requests) if max_concurrent_requests else None
        )
        self._session = requests.Session()
        # https://requests.readthedocs.io/en/latest/api/#requests.adapters.HTTPAdapter: the
        # default adapter keeps 10 connections per host; past that, extra ones are discarded.
        adapter = HTTPAdapter(pool_maxsize=pool_maxsize)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)
        self._session.headers["User-Agent"] = user_agent
        self._session.auth = auth

    def close(self) -> None:
        """Close the pooled connections. A client that is used again opens new ones."""
        self._session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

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
        where, shown_url, sent_url = _check(url, params)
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

        return self._result(where, sent_url, response, outcome, retries=attempt - 1)

    def _attempt(
        self, url: str, params: Params | None, where: str
    ) -> tuple[requests.Response | None, str, int]:
        """One request: its response (None if none came), the outcome in a few words, and ms."""
        started = time.perf_counter()
        response: requests.Response | None = None
        try:
            response = self._send(url, params)
            outcome = str(response.status_code)
        except _UNSENDABLE as error:
            raise InvalidRequestError(
                f"Could not send a request to {where}: {type(error).__name__}"
            ) from None
        except requests.RequestException as error:
            outcome = _unreachable(error)
        return response, outcome, round((time.perf_counter() - started) * 1000)

    def _send(self, url: str, params: Params | None) -> requests.Response:
        if self._in_flight is None:
            return self._session.get(url, params=params, timeout=self._timeout)
        with self._in_flight:
            return self._session.get(url, params=params, timeout=self._timeout)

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
        elif (
            response is not None
            and response.status_code == HTTPStatus.TOO_MANY_REQUESTS
            and not self._retry.retry_429_without_retry_after
        ):
            return None
        if self._retry.jitter_seconds > 0:
            wait += self._jitter(0, self._retry.jitter_seconds)
        return wait

    def _result(
        self,
        where: str,
        sent_url: str,
        response: requests.Response | None,
        outcome: str,
        retries: int,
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
        if response.ok:
            try:
                body = response.json()
            except requests.JSONDecodeError:
                raise InvalidResponseError(
                    f"{where} did not answer with JSON", status=status, body_excerpt=excerpt
                ) from None
            return JsonResponse(body=body, headers=response.headers, url=response.url)

        message = f"{where} answered {_status(status)}{self._reason(response, sent_url)}{after}"
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            asked = _retry_after(response)
            if asked is not None or not self._retry.retry_429_without_retry_after:
                raise QuotaExhaustedError(
                    message, retry_after_seconds=asked, status=status, body_excerpt=excerpt
                )
        if status >= 500 or status in TRANSIENT_STATUS_CODES:  # noqa: PLR2004
            raise UpstreamUnavailableError(message, status=status, body_excerpt=excerpt)
        raise UpstreamRejectedError(message, status=status, body_excerpt=excerpt)

    def _reason(self, response: requests.Response, sent_url: str) -> str:
        """`: <the API's reason>`, if a connector reads one and it is safe to repeat; else ``."""
        if self._error_reason is None:
            return ""
        try:
            reason = self._error_reason(response)
        except Exception:
            # A reader that breaks on an odd body must not hide the failure it was reading.
            return ""
        return f": {reason}" if reason is not None and _safe_reason(reason, sent_url) else ""


def _safe_reason(reason: str, sent_url: str) -> bool:
    """Short, one printable line, and no value of the request's query in it: an API's reason can
    quote what it was sent, and what it was sent is not for everyone to read."""
    if not reason or len(reason) > MAX_REASON_CHARS or not reason.isprintable():
        return False
    sent = (
        token
        for _, value in parse_qsl(urlsplit(sent_url).query)
        for token in value.split(",")
        if len(token) >= 3  # noqa: PLR2004 - shorter tokens ("ms", "1") match words by chance
    )
    lowered = reason.lower()
    return not any(token.lower() in lowered for token in sent)


def location(url: str) -> str:
    """Where a URL points, safe to show anyone: host, port and path; no credentials, no query."""
    parts = urlsplit(url)
    host = parts.hostname or "an unknown host"
    port = f":{parts.port}" if parts.port else ""
    return f"{host}{port}{parts.path}"


def _check(url: str, params: Params | None) -> tuple[str, str, str]:
    """The URL's safe location, its loggable form and the URL as sent, or `InvalidRequestError` if
    it is not a URL a GET can be sent to."""
    try:
        prepared = requests.Request("GET", url, params=params).prepare().url or url
        scheme = urlsplit(prepared).scheme
    except (requests.RequestException, ValueError) as error:
        raise InvalidRequestError(
            f"Not a URL a request can go to: {type(error).__name__}"
        ) from None
    if scheme not in {"http", "https"}:
        raise InvalidRequestError(f"Not a URL a request can go to: unsupported scheme {scheme!r}")
    return location(prepared), _loggable(prepared), prepared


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
        case requests.exceptions.ConnectTimeout():
            return "timed out connecting"
        case requests.Timeout():
            return "timed out waiting for the answer"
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
