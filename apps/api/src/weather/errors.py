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


class ServiceBusyError(WeatherError):
    """The server cannot take this request now (busy, or shutting down): try again in
    `retry_after_seconds`."""

    def __init__(self, message: str, retry_after_seconds: int) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class RunOutcomeUnknownError(DatabaseUnavailableError):
    """The database stopped answering while it confirmed a run's save, and asked afterwards, could
    not say it committed or aborted (unreachable, or that COMMIT still in progress): the run
    `run_id` may exist."""

    def __init__(self, run_id: object) -> None:
        super().__init__(f"Whether run {run_id} was stored is unknown")
        self.run_id = run_id
