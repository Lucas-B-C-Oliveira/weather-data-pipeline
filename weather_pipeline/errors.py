"""Errors the pipeline raises on purpose, so callers can tell them from bugs."""


class WeatherPipelineError(Exception):
    """Base class for every expected failure."""


class ConnectorError(WeatherPipelineError):
    """An external API was unreachable, refused the request or broke its contract."""


class CityNotFoundError(WeatherPipelineError):
    """The geocoding API knows no city with the given name."""


class NoWeatherDataError(WeatherPipelineError):
    """There is no reading to work with."""
