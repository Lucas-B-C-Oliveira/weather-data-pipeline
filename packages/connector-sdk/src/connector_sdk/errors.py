"""What can go wrong with an external API, so callers react to the kind, not the message."""


class ConnectorError(Exception):
    """Base class: an external API could not give usable data."""


class UpstreamUnavailableError(ConnectorError):
    """Unreachable, timed out, rate limited or failing (5xx), even after retrying."""


class UpstreamRejectedError(ConnectorError):
    """The API refused the request (4xx other than 429): retrying would not help."""


class InvalidResponseError(ConnectorError):
    """The API answered, but not with what its contract promises."""
