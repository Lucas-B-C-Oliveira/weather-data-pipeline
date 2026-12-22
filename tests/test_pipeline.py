import pytest

from weather_pipeline.cities import DEFAULT_CITIES
from weather_pipeline.errors import NoWeatherDataError
from weather_pipeline.pipeline import WeatherPipeline
from weather_pipeline.processing import CITY
from weather_pipeline.storage import WeatherHistory


class FakeConnector:
    def __init__(self, readings):
        self._readings = readings

    def fetch_current(self, cities):
        return self._readings


@pytest.fixture
def history(tmp_path) -> WeatherHistory:
    return WeatherHistory(tmp_path / "history.db")


def test_run_stores_the_readings_and_returns_the_report(history, readings):
    report = WeatherPipeline(FakeConnector(readings), history).run(DEFAULT_CITIES)

    assert report[CITY].tolist() == ["New York", "Tokyo", "London"]
    assert len(history.latest()) == 3


@pytest.mark.parametrize("cities", [[], DEFAULT_CITIES])
def test_run_fails_clearly_without_data(history, cities):
    with pytest.raises(NoWeatherDataError):
        WeatherPipeline(FakeConnector([]), history).run(cities)
