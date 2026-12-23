"""The HTTP client every connector builds on. It knows HTTP, not any particular API.

- Two timeouts on every request: to connect, and to wait for the answer.
- Retries every network error (a refused connection, a reset, a TLS failure too, even one that
  cannot recover, such as a bad certificate), timeouts, 429, 500, 502, 503 and 504, with
  exponential backoff and optional jitter, honouring `Retry-After`. Only idempotent requests (GET)
  are retried. A 429 that still stands after them is a spent quota (`QuotaExhaustedError`) when
  it says when to come back (`Retry-After`), or, if the policy says so, when it does not.
- A deadline on the whole call (`deadline_seconds`): waiting for a slot, every attempt, the waits
  between them and reading the body, a socket read at a time. Not DNS resolution: a hung resolver
  can make a call outlast it (see `transport.py`).
- A pool of `requests.Session`s, one lent per request: the idle ones are capped (`pool_maxsize`,
  or the in-flight cap `max_concurrent_requests`); with no in-flight cap, busy threads can each
  hold one at once. `close()` or `with` releases them.
- Optional client-side limits: calls spaced out per second, and a budget per minute, hour or day
  that stops calls before the API's own quota would. A call may weigh more than one.
- An auth that can renew its credential (`RenewableAuth`, such as OAuth) gets one more attempt
  after a 401, made like any other: counted by both limits and logged.
- One log line per attempt that ends in an answer or a network error: method, URL (secrets
  masked), status or error, duration, attempt number and the wait before the next one. An
  attempt cut by the deadline, a body over the size cap or a refused redirect raises its typed
  error without a line of its own.
- Failures become typed errors (see `errors.py`), never raw `requests` exceptions. Their text names
  at most the host and path, never the query or credentials. Of the API's answer it repeats only
  the reason a connector's `error_reason` reads from it, when that is short, one line, and echoes
  nothing of the request's query.
"""

import json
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
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests
import urllib3
from requests.auth import AuthBase

from connector_sdk.errors import (
    BODY_EXCERPT_CHARS,
    InvalidRequestError,
    InvalidResponseError,
    QuotaExhaustedError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
    printable,
)
from connector_sdk.rate_limit import CallBudget, RateLimiter
from connector_sdk.transport import SessionPool, watched_session, watching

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


@dataclass(frozen=True, slots=True)
class FailedResponse:
    """A non-2xx answer, as a connector's hooks see it: no `requests` type leaks out of the SDK."""

    status: int
    headers: Mapping[str, str]
    text: str

    def json(self) -> Any:
        """The body as JSON, or None when it is not JSON."""
        try:
            return parse_json(self.text)
        except ValueError:
            return None


def parse_json(body: bytes | str) -> Any:
    """JSON, or `ValueError`: also for a document nested past Python's recursion limit (200,000
    `[` fit in a few hundred KB), which `json.loads` raises as `RecursionError`. Bytes are read as
    UTF-8 (RFC 8259 §8.1: JSON exchanged between systems "MUST be encoded using UTF-8")."""
    try:
        return json.loads(body)
    except RecursionError:
        raise ValueError("JSON nested too deeply") from None


# Reads an API's own explanation from a failed answer (e.g. Open-Meteo's `reason`); None if none.
type ErrorReason = Callable[[FailedResponse], str | None]
# Says whether a failed answer means a quota is spent, for APIs that do not say it with a 429
# (Open-Meteo answers 403 "Your API key is over quota.").
type QuotaSpent = Callable[[FailedResponse], bool]

# How much of a body is read per call on the socket: `read1` makes one call at most, so a server
# that sends a byte at a time cannot hold a read past the deadline
# (https://docs.python.org/3/library/io.html#io.BufferedReader.read1).
_READ_CHUNK_BYTES = 64 * 1024

# Redirects followed in one attempt, all on the first URL's origin.
MAX_REDIRECTS = 5

# A call's total time, retries and waits included, unless the client says otherwise.
DEFAULT_DEADLINE_SECONDS = 60.0

# The most a body may hold once decoded, unless the client says otherwise: a few kilobytes of gzip
# can decode to gigabytes, and the body is kept in memory to parse.
DEFAULT_MAX_RESPONSE_BYTES = 10 * 1024 * 1024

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
    # A read timeout: the request reached the server, which may still be working on it or have it
    # queued. Retrying sends a duplicate; an API that asks clients not to do that sets False.
    retry_read_timeouts: bool = True


class HttpClient:
    def __init__(  # noqa: PLR0913 - every option is a separate concern of the client
        self,
        *,
        timeout_seconds: float = 10,
        connect_timeout_seconds: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
        deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        retry: RetryPolicy = RetryPolicy(),
        max_requests_per_second: float | None = None,
        call_budget: CallBudget | None = None,
        auth: AuthBase | None = None,
        user_agent: str = "connector-sdk/1.0",
        pool_maxsize: int = 10,
        max_concurrent_requests: int | None = None,
        error_reason: ErrorReason | None = None,
        quota_spent: QuotaSpent | None = None,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[float, float], float] = random.uniform,
    ) -> None:
        """`auth` plugs in any `requests` authentication (API key, bearer token, OAuth...).

        `timeout_seconds` is how long the server may take to answer once connected (requests'
        read timeout: the wait between bytes, in practice before the first one);
        `connect_timeout_seconds` how long to wait for the connection itself. Neither bounds the
        whole call, and a server sending a byte at a time resets the read timeout with each one:
        `deadline_seconds` does bound it, waiting for a free slot, every attempt, the waits
        between them and reading the body included. Past it, `UpstreamUnavailableError`. It does
        not cover DNS resolution (see `transport.py`).

        `max_response_bytes` caps a body, counted as it is decoded (10 MiB by default): past it,
        `InvalidResponseError`, before the rest is read.

        `max_requests_per_second` spaces calls out; `call_budget` stops them once an API's quota
        (per minute, hour, day...) is spent. Every attempt, retries and the repeat after a 401
        included, counts against both.

        `pool_maxsize` is how many idle connections the client keeps open for reuse (10, requests'
        own default per host), unless `max_concurrent_requests` caps it lower.
        `max_concurrent_requests` caps the requests in flight at once, for APIs that refuse more.
        `error_reason` reads the API's own explanation from a failed answer; `quota_spent` says
        whether a failed answer means a quota is spent (`QuotaExhaustedError`).

        Each request borrows a `requests.Session` from the client's pool and gives it back: no two
        threads use one at once, since requests promises no thread safety for a shared Session
        (psf/requests#2766), and none outlives its request.
        """
        if timeout_seconds <= 0 or connect_timeout_seconds <= 0 or deadline_seconds <= 0:
            raise ValueError("timeouts must be positive")
        if pool_maxsize < 1:
            raise ValueError("pool_maxsize must be at least 1")
        if max_response_bytes < 1:
            raise ValueError("max_response_bytes must be at least 1")
        if max_concurrent_requests is not None and max_concurrent_requests < 1:
            raise ValueError("max_concurrent_requests must be at least 1")
        # requests takes (connect, read) as a tuple.
        self._timeout = (connect_timeout_seconds, timeout_seconds)
        self._deadline_seconds = deadline_seconds
        self._max_response_bytes = max_response_bytes
        self._retry = retry
        self._rate_limiter = (
            RateLimiter(max_requests_per_second) if max_requests_per_second else None
        )
        self._call_budget = call_budget
        self._auth = auth
        self._error_reason = error_reason
        self._quota_spent = quota_spent
        self._sleep = sleep
        self._jitter = jitter
        self._in_flight = (
            threading.BoundedSemaphore(max_concurrent_requests) if max_concurrent_requests else None
        )
        self._user_agent = user_agent
        # Sessions are lent one request at a time and kept idle up to the in-flight cap (or
        # `pool_maxsize` without one): no thread holds one past its request, so threads that come
        # and go (a server's worker pool) leave no Session or socket behind.
        self._sessions = SessionPool(
            self._new_session, keep=max_concurrent_requests or pool_maxsize
        )

    def _new_session(self) -> requests.Session:
        session = watched_session(self._user_agent)
        session.auth = self._auth
        return session

    def close(self) -> None:
        """Close every pooled connection. A client used again opens new ones."""
        self._sessions.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def get_json(
        self,
        url: str,
        params: Params | None = None,
        *,
        weight: float = 1.0,
        headers: Mapping[str, str] | None = None,
        authenticated: bool = True,
    ) -> Any:
        """GET `url` and return its JSON body, or raise a `ConnectorError` subclass."""
        return self.get_json_response(
            url, params, weight=weight, headers=headers, authenticated=authenticated
        ).body

    def get_json_response(
        self,
        url: str,
        params: Params | None = None,
        *,
        weight: float = 1.0,
        headers: Mapping[str, str] | None = None,
        authenticated: bool = True,
    ) -> JsonResponse:
        """Like `get_json`, but also keeps the headers and final URL (e.g. for `Link` paging).

        Retries network errors (any, TLS failures included), timeouts, 429, 500, 502, 503, 504, with
        exponential backoff or the wait `Retry-After` asks for. Only GET, safe to repeat, is
        retried. `weight` is what one attempt costs against `call_budget`, for APIs that count a
        big request as several calls. Every attempt is charged: whether an API counts a failed
        one varies, and counting it errs on the safe side. One log line per attempt that ends in an
        answer or a network error: URL (secrets masked), status or error, duration, attempt
        number, and the wait before the next one (an attempt cut by the deadline, a body over the
        cap or a refused redirect raises without one).
        `headers` go with this request only and are never logged: the place for an API key.
        `authenticated=False` sends the request without the client's `auth` (and without a
        `.netrc` login): for a URL an API named, on a host the credentials are not meant for.
        """
        if not (math.isfinite(weight) and weight > 0):
            raise ValueError("weight must be a positive number")
        where, shown_url, sent_url = _check(url, params)
        deadline = _Deadline(self._deadline_seconds, where)
        call = _Call(url, params, headers, authenticated)
        attempts = self._retry.max_retries + 1
        attempt = 0
        renewed = False
        while True:
            attempt += 1
            answer, failure, outcome, elapsed_ms = self._attempt(call, weight, deadline)
            renewing = authenticated and not renewed and self._may_renew(answer)
            if renewing:
                renewed = True
                attempts += 1
                wait: float | None = 0
                then = ", credential rejected: renewing it and retrying"
            else:
                wait = self._wait_before_retry(attempt, attempts, answer, failure)
                if wait is not None and wait >= deadline.left():
                    wait = None  # no time for another attempt: the last outcome is the answer
                then = f", retrying in {wait:g} s" if wait is not None else ""
            logger.info(
                "GET %s → %s in %d ms (attempt %d/%d%s)",
                shown_url, outcome, elapsed_ms, attempt, attempts, then,
            )  # fmt: skip
            if wait is None:
                break
            if renewing and answer is not None:
                with watching(deadline.ends):
                    self._renew(answer.response)
            else:
                self._sleep(wait)

        secrets = list(headers.values()) if headers else []
        return self._result(where, sent_url, secrets, answer, outcome=outcome, retries=attempt - 1)

    def _attempt(
        self, call: _Call, weight: float, deadline: _Deadline
    ) -> tuple[_Answer | None, requests.RequestException | None, str, int]:
        """One request, within the deadline: its answer (None if none came), what failed, the
        outcome in a few words, and ms. A free slot and the rate limiter's turn come first, each
        waited for only while the deadline allows, and the budget is charged only then: a call
        that cannot go out in time spends nothing."""
        self._take_slot(deadline)
        try:
            if self._rate_limiter and not self._rate_limiter.wait(within=deadline.check()):
                raise deadline.expired()
            if self._call_budget:
                self._call_budget.spend(weight)
            started = time.perf_counter()
            answer: _Answer | None = None
            failure: requests.RequestException | None = None
            try:
                with watching(deadline.ends) as watch:
                    answer = self._send(call, deadline)
                if watch.fired:
                    # A socket shut mid-headers can read as their end: the answer is cut short.
                    raise deadline.expired()
                outcome = str(answer.response.status_code)
            except _UNSENDABLE as error:
                raise InvalidRequestError(
                    f"Could not send a request to {deadline.where}: {type(error).__name__}"
                ) from None
            except requests.RequestException as error:
                if deadline.left() <= 0:  # the watchdog cut it: the deadline is the reason
                    raise deadline.expired() from None
                failure = error
                outcome = _unreachable(error)
            except UpstreamUnavailableError:
                # A token request cut by the same watchdog (OAuth) fails as unreachable.
                if deadline.left() <= 0:
                    raise deadline.expired() from None
                raise
            return answer, failure, outcome, round((time.perf_counter() - started) * 1000)
        finally:
            if self._in_flight is not None:
                self._in_flight.release()

    def _take_slot(self, deadline: _Deadline) -> None:
        if self._in_flight is None:
            deadline.check()
        elif not self._in_flight.acquire(timeout=deadline.check()):
            raise deadline.expired()

    def _send(self, call: _Call, deadline: _Deadline) -> _Answer:
        """The request and its whole body, on a Session lent for this request only. The
        watchdog around it (`watching`) shuts the socket down at the deadline, whatever the
        server drips: status line, headers or a body that never decodes to anything."""
        connect, read = self._timeout
        url, params = call.url, call.params
        with self._sessions.lend() as session:
            for _ in range(MAX_REDIRECTS + 1):
                left = deadline.check()
                # Redirects are followed here, not by requests: requests strips only
                # Authorization when a redirect changes host, and would carry the call's own
                # headers (an API key) anywhere a `Location` names, even from https to http.
                response = session.get(
                    url,
                    params=params,
                    headers=call.headers,
                    # A no-op auth overrides the Session's, and keeps requests from reading
                    # `.netrc`.
                    auth=None if call.authenticated else _NO_AUTH,
                    timeout=(min(connect, left), min(read, left)),
                    stream=True,
                    allow_redirects=False,
                )
                with response:
                    if response.is_redirect:
                        url, params = self._redirect_target(call, response, deadline), None
                        continue
                    body = read_body(
                        response, self._max_response_bytes, deadline.where, deadline.check
                    )
                return _Answer(response, body)
        raise InvalidResponseError(f"{deadline.where} redirected more than {MAX_REDIRECTS} times")

    @staticmethod
    def _redirect_target(call: _Call, response: requests.Response, deadline: _Deadline) -> str:
        """Where a redirect leads, if it stays on the call's origin; `InvalidResponseError` if it
        leaves it. Our requests are GETs, so every redirect status is followed with a GET."""
        target = urljoin(response.url, response.headers["Location"])
        if not same_origin(call.url, target):
            raise InvalidResponseError(
                f"{deadline.where} redirected to another host "
                f"({printable(location(target), 60)}): not followed",
                status=response.status_code,
            )
        return target

    def _may_renew(self, answer: _Answer | None) -> bool:
        return (
            answer is not None
            and answer.response.status_code == HTTPStatus.UNAUTHORIZED
            and isinstance(self._auth, RenewableAuth)
        )

    def _renew(self, response: requests.Response) -> None:
        if isinstance(self._auth, RenewableAuth):
            self._auth.renew(response.request)

    def _wait_before_retry(
        self,
        attempt: int,
        attempts: int,
        answer: _Answer | None,
        failure: requests.RequestException | None,
    ) -> float | None:
        """Seconds to wait before the next attempt, or None when there is none to make."""
        if attempt >= attempts:
            return None
        response = answer.response if answer is not None else None
        if response is not None and response.status_code not in TRANSIENT_STATUS_CODES:
            return None
        if isinstance(failure, requests.exceptions.ReadTimeout) and not (
            self._retry.retry_read_timeouts
        ):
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

    def _result(  # noqa: PLR0913 - what the last attempt left, and what to keep out of messages
        self,
        where: str,
        sent_url: str,
        secrets: list[str],
        answer: _Answer | None,
        *,
        outcome: str,
        retries: int,
    ) -> JsonResponse:
        """The JSON the last attempt brought, or the typed error for what went wrong."""
        after = _after(retries)
        if answer is None:
            # requests' own text repeats the full URL, query included, and the connection pool's
            # internals: what failed, and which host, is all a reader needs.
            raise UpstreamUnavailableError(f"Could not reach {_host(where)}: {outcome}{after}")
        response = answer.response
        status = response.status_code
        if 200 <= status < 300:  # noqa: PLR2004 - a 3xx left here (no Location) is not an answer
            try:
                # The bytes, as UTF-8 (`parse_json`): the server's charset is not needed, and a
                # bogus one cannot break the parse.
                body = parse_json(answer.body)
            except ValueError:
                raise InvalidResponseError(
                    f"{where} did not answer with JSON",
                    status=status,
                    body_excerpt=answer.text()[:BODY_EXCERPT_CHARS],
                ) from None
            return JsonResponse(body=body, headers=response.headers, url=response.url)

        text = answer.text()
        excerpt = text[:BODY_EXCERPT_CHARS]

        failed = FailedResponse(status=status, headers=response.headers, text=text)
        reason = self._reason(failed, sent_url, secrets)
        message = f"{where} answered {_status(status)}{reason}{after}"
        if self._quota_spent is not None and _asks(self._quota_spent, failed):
            raise QuotaExhaustedError(
                message,
                retry_after_seconds=_retry_after(response),
                status=status,
                body_excerpt=excerpt,
            )
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            asked = _retry_after(response)
            if asked is not None or not self._retry.retry_429_without_retry_after:
                raise QuotaExhaustedError(
                    message, retry_after_seconds=asked, status=status, body_excerpt=excerpt
                )
        if status >= 500 or status in TRANSIENT_STATUS_CODES:  # noqa: PLR2004
            raise UpstreamUnavailableError(message, status=status, body_excerpt=excerpt)
        raise UpstreamRejectedError(message, status=status, body_excerpt=excerpt)

    def _reason(self, failed: FailedResponse, sent_url: str, secrets: list[str]) -> str:
        """`: <the API's reason>`, if a connector reads one and it is safe to repeat; else ``."""
        if self._error_reason is None:
            return ""
        try:
            reason = self._error_reason(failed)
        except Exception:
            # A reader that breaks on an odd body must not hide the failure it was reading.
            return ""
        if reason is None or not _safe_reason(reason, sent_url, secrets):
            return ""
        return f": {reason}"


@dataclass(frozen=True, slots=True)
class _Call:
    """What one call asks for, the same on every attempt."""

    url: str
    params: Params | None
    headers: Mapping[str, str] | None
    authenticated: bool


class _NoAuth(AuthBase):
    """Sends a request as it is: no credentials."""

    def __call__(self, request: requests.PreparedRequest) -> requests.PreparedRequest:
        return request


_NO_AUTH = _NoAuth()


def read_body(
    response: requests.Response, limit: int, where: str, check: Callable[[], object]
) -> bytes:
    """A streamed response's body, decoded, refused past `limit` bytes (`InvalidResponseError`).
    `check` runs after each chunk, to stop at a deadline. `read1` gives at most
    `_READ_CHUNK_BYTES` decoded bytes a call, so counting them stops a compressed bomb within one
    chunk of the cap. urllib3's errors while reading come out as requests' own."""
    chunks = []
    size = 0
    try:
        while chunk := response.raw.read1(_READ_CHUNK_BYTES, decode_content=True):
            size += len(chunk)
            if size > limit:
                raise InvalidResponseError(
                    f"{where} answered more than {limit:,} bytes", status=response.status_code
                )
            chunks.append(chunk)
            check()
    except urllib3.exceptions.HTTPError as error:
        raise _as_requests_error(error) from error
    return b"".join(chunks)


@dataclass(frozen=True, slots=True)
class _Answer:
    """A response and its body, read in full within the deadline."""

    response: requests.Response
    body: bytes

    def text(self) -> str:
        """The body as text, in the charset the server names, or UTF-8 when it names none, or
        one Python does not know (`charset=x-bogus`)."""
        try:
            return self.body.decode(self.response.encoding or "utf-8", errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


class _Deadline:
    """The time a whole call may take, from its first wait to its last byte."""

    def __init__(self, seconds: float, where: str) -> None:
        self.seconds = seconds
        self.where = where
        self.ends = time.monotonic() + seconds

    def left(self) -> float:
        return self.ends - time.monotonic()

    def check(self) -> float:
        """The seconds left, or `UpstreamUnavailableError` if there are none."""
        left = self.left()
        if left <= 0:
            raise self.expired()
        return left

    def expired(self) -> UpstreamUnavailableError:
        return UpstreamUnavailableError(
            f"{_host(self.where)} gave no answer within {self.seconds:g} s"
        )


def _host(where: str) -> str:
    return where.split("/", 1)[0]


def _asks(hook: QuotaSpent, failed: FailedResponse) -> bool:
    try:
        return hook(failed)
    except Exception:
        # As with `error_reason`: a hook that breaks leaves the failure as it was.
        return False


def _safe_reason(reason: str, sent_url: str, secrets: list[str]) -> bool:
    """Short, one printable line, and nothing the request sent in it (a query value, a header
    such as an API key): an API's reason can quote what it was sent, and that is not for everyone
    to read."""
    # `isprintable` is False for a NUL, a lone surrogate (`\ud800`) and any control character.
    if not reason or len(reason) > MAX_REASON_CHARS or not reason.isprintable():
        return False
    values = [value for _, value in parse_qsl(urlsplit(sent_url).query)] + secrets
    sent = (
        token
        for value in values
        for token in value.split(",")
        if len(token) >= 3  # noqa: PLR2004 - shorter tokens ("ms", "1") match words by chance
    )
    lowered = reason.lower()
    return not any(token.lower() in lowered for token in sent)


def same_origin(first: str, other: str) -> bool:
    """Whether credentials for `first` may go to `other`: same host, and same scheme and port, or
    http upgraded to https on their default ports. The rule requests applies to redirects
    (`SessionRedirectMixin.should_strip_auth`); a downgrade from https to http is never the same.
    """
    a, b = urlsplit(first), urlsplit(other)
    if (a.hostname or "").lower() != (b.hostname or "").lower():
        return False
    default = {"http": 80, "https": 443}
    a_port, b_port = a.port or default.get(a.scheme), b.port or default.get(b.scheme)
    if (a.scheme, a_port) == (b.scheme, b_port):
        return True
    return (a.scheme, a_port, b.scheme, b_port) == ("http", 80, "https", 443)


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


def _as_requests_error(error: urllib3.exceptions.HTTPError) -> requests.RequestException:
    """What requests itself raises for a failure while reading a streamed body (its
    `Response.iter_content` does the same mapping), so one `except` handles every failure."""
    match error:
        case urllib3.exceptions.ReadTimeoutError():
            return requests.exceptions.ReadTimeout(str(error))
        case urllib3.exceptions.SSLError():
            return requests.exceptions.SSLError(str(error))
        case urllib3.exceptions.DecodeError():
            return requests.exceptions.ContentDecodingError(str(error))
        case urllib3.exceptions.ProtocolError():
            return requests.exceptions.ChunkedEncodingError(str(error))
        case _:
            return requests.exceptions.ConnectionError(str(error))


def _name_unresolved(error: BaseException) -> bool:
    """Whether a DNS lookup failed somewhere in the error's chain: urllib3 raises
    `NameResolutionError`, wrapped by `MaxRetryError` (its `reason`) and by requests (`args`)."""
    seen: set[int] = set()
    pending: list[object] = [error]
    while pending:
        current = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, urllib3.exceptions.NameResolutionError):
            return True
        pending.extend([*current.args, current.__cause__, current.__context__])
        if isinstance(current, urllib3.exceptions.MaxRetryError):
            pending.append(current.reason)
    return False


def _unreachable(error: requests.RequestException) -> str:  # noqa: PLR0911 - one per kind
    """What kept the request from an answer, in a few words."""
    if _name_unresolved(error):
        return "its name could not be resolved (offline, or no DNS)"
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
