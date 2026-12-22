"""Errors raised on purpose, so callers can tell an expected failure from a bug.

Failures of external APIs are the SDK's `connector_sdk.ConnectorError` and its subclasses.
"""


class WeatherError(Exception):
    """Base class for every expected failure of this project."""


class RunNotFoundError(WeatherError):
    """No collection run has the requested id."""
