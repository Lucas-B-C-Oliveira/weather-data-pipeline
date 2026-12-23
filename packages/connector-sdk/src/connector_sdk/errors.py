"""What can go wrong with an external API, so callers react to the kind, not the message.

An error's text is short and safe to show anyone: where (at most host and path, never the query or
credentials), the status and a few words. The API's body stays out of it, since it can echo a
request's secrets: `status` and `body_excerpt` keep it, for logs. Only a reason a connector reads
from it (e.g. Open-Meteo's `reason`) may be repeated, and only when short and free of the query.
"""

# How much of an upstream body an error keeps, for logs: enough to read the API's own reason.
BODY_EXCERPT_CHARS = 200


def printable(text: str, limit: int = 80) -> str:
    """Upstream text made safe for a message: every character that is not printable (a NUL, a lone
    surrogate such as U+D800, a newline) written as its escape, and the whole cut to `limit`.
    The result is valid UTF-8 and one line, so it can be logged, shown and stored (PostgreSQL's
    text and jsonb refuse NUL and surrogates). JSON parsers accept both, so an API can send them.
    """
    safe = "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)
    return safe if len(safe) <= limit else f"{safe[: limit - 1]}…"


class ConnectorError(Exception):
    """Base class: an external API could not give usable data."""

    def __init__(
        self, message: str, *, status: int | None = None, body_excerpt: str | None = None
    ) -> None:
        super().__init__(message)
        # The HTTP status the API answered, when it answered.
        self.status = status
        # The start of the API's answer, for logs only: never part of the message.
        self.body_excerpt = body_excerpt


class UpstreamUnavailableError(ConnectorError):
    """Unreachable, timed out, rate limited (429), failing (5xx) or silent past the call's deadline.
    The transient ones (429, 500, 502, 503, 504, connection errors, timeouts) were retried first,
    as the policy and the deadline allowed; any other 5xx was not."""


class QuotaExhaustedError(UpstreamUnavailableError):
    """A quota is spent: the client's own budget refused the call before sending it (`status`
    None); the API answered 429 with a `Retry-After`, after any retries the policy allows, or
    without one when the policy reads that as a spent quota (`status` 429); or the connector's
    `quota_spent` hook read the answer as a spent quota (e.g. Open-Meteo's 403 "over quota").

    `retry_after_seconds` says when the call would fit again (the budget's own count, or the API's
    `Retry-After`); None when that is unknown, or never (it weighs more than a whole quota)."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        status: int | None = None,
        body_excerpt: str | None = None,
    ) -> None:
        super().__init__(message, status=status, body_excerpt=body_excerpt)
        self.retry_after_seconds = retry_after_seconds


class UpstreamRejectedError(ConnectorError):
    """The API refused the request (a 4xx other than 429, unless the connector's `quota_spent`
    hook reads it as a spent quota): retrying would not help."""


class InvalidRequestError(ConnectorError):
    """The request could not be built (a malformed URL, say): nothing was sent."""


class InvalidResponseError(ConnectorError):
    """The API answered, but not with what its contract promises."""
