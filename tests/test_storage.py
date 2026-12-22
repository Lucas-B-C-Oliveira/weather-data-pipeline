from dataclasses import replace
from datetime import timedelta

import pandas as pd
import pytest

from weather_pipeline.processing import build_report
from weather_pipeline.storage import WeatherHistory, export_csv


@pytest.fixture
def history(tmp_path) -> WeatherHistory:
    return WeatherHistory(tmp_path / "history.db")


def test_exported_csv_reads_back_the_same(readings, tmp_path):
    report = build_report(readings)
    path = tmp_path / "output" / "weather_data.csv"

    export_csv(report, path)

    pd.testing.assert_frame_equal(pd.read_csv(path), report)


def test_saving_the_same_observation_twice_updates_it(history, readings):
    corrected = replace(readings[0], temperature_c=11)

    history.save([readings[0]])
    history.save([corrected])

    assert history.latest() == [corrected]


def test_latest_returns_only_the_newest_reading_of_each_city(history, readings):
    new_york, tokyo, _ = readings
    newer_tokyo = replace(tokyo, observed_at=tokyo.observed_at + timedelta(hours=1))

    history.save([new_york, newer_tokyo, tokyo])

    assert history.latest() == [new_york, newer_tokyo]


def test_latest_is_empty_before_the_first_run(history):
    assert history.latest() == []
