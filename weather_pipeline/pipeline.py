"""The pipeline itself: collect, store and process."""

import logging
from collections.abc import Sequence

import pandas as pd

from weather_pipeline.connectors.base import WeatherConnector
from weather_pipeline.errors import NoWeatherDataError
from weather_pipeline.models import City
from weather_pipeline.processing import build_report
from weather_pipeline.storage import WeatherHistory

logger = logging.getLogger(__name__)


class WeatherPipeline:
    def __init__(self, connector: WeatherConnector, history: WeatherHistory) -> None:
        self._connector = connector
        self._history = history

    def run(self, cities: Sequence[City]) -> pd.DataFrame:
        if not cities:
            raise NoWeatherDataError("None of the requested cities could be found")

        readings = self._connector.fetch_current(cities)
        logger.info("Collected %d of %d cities", len(readings), len(cities))
        if not readings:
            raise NoWeatherDataError("No city returned valid weather data")

        self._history.save(readings)
        return build_report(readings)
