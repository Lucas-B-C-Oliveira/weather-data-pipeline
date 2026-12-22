"""What can go wrong with an external API, so callers react to the kind, not the message."""


class ConnectorError(Exception):
    """Base class: an external API could not give usable data."""


class UpstreamUnavailableError(ConnectorError):
    """Unreachable, timed out, rate limited (429) or failing (5xx). The transient ones (429, 500,
    502, 503, 504, connection errors, timeouts) were retried first; any other 5xx was not."""


class QuotaExhaustedError(UpstreamUnavailableError):
    """The client's own budget for the API's quota is spent: the call was not even sent."""


class UpstreamRejectedError(ConnectorError):
    """The API refused the request (4xx other than 429): retrying would not help."""


class InvalidResponseError(ConnectorError):
    """The API answered, but not with what its contract promises."""
