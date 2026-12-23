"""What can go wrong with an external API, so callers react to the kind, not the message.

An error's text is short and safe to show anyone: where (at most host and path, never the query or
credentials), the status and a few words. The API's body stays out of it, since it can echo a
request's secrets: `status` and `body_excerpt` keep it, for logs. Only a reason a connector reads
from it (e.g. Open-Meteo's `reason`) may be repeated, and only when short and free of the query.
"""

# How much of an upstream body an error keeps, for logs: enough to read the API's own reason.
BODY_EXCERPT_CHARS = 200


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
    """Unreachable, timed out, rate limited (429) or failing (5xx). The transient ones (429, 500,
    502, 503, 504, connection errors, timeouts) were retried first; any other 5xx was not."""


class QuotaExhaustedError(UpstreamUnavailableError):
    """A quota is spent: either the client's own budget refused the call before sending it
    (`status` None), or the API answered 429 with a `Retry-After`, after any retries the policy
    allows, or without one when the policy reads that as a spent quota (`status` 429).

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
    """The API refused the request (4xx other than 429): retrying would not help."""


class InvalidRequestError(ConnectorError):
    """The request could not be built (a malformed URL, say): nothing was sent."""


class InvalidResponseError(ConnectorError):
    """The API answered, but not with what its contract promises."""
