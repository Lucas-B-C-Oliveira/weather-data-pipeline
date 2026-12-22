"""Errors raised on purpose, so callers can tell an expected failure from a bug."""


class WeatherError(Exception):
    """Base class for every expected failure."""


class ConnectorError(WeatherError):
    """An external API was unreachable, refused the request or broke its contract."""


class RunNotFoundError(WeatherError):
    """No collection run has the requested id."""
