"""Errors raised on purpose, so callers can tell an expected failure from a bug.

Failures of external APIs are the SDK's `connector_sdk.ConnectorError` and its subclasses.
"""


class WeatherError(Exception):
    """Base class for every expected failure of this project."""


class ConfigurationError(WeatherError):
    """A required setting is missing or invalid."""


class DatabaseUnavailableError(WeatherError):
    """The database cannot be reached, whatever database it is."""


class CollectionRunNotFoundError(WeatherError):
    """No collection run has the requested id."""


class RateLimitedError(WeatherError):
    """Too many requests: the caller should wait `retry_after_seconds` and try again."""

    def __init__(self, message: str, retry_after_seconds: int) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
