import pandas as pd
import pytest

from tests.conftest import TOKYO, reading
from weather.export.csv import to_csv
from weather.process.report import Metric, build_report, rank_cities


def test_converts_units_like_the_exercise_example(readings):
    report = build_report(readings)

    assert report[["city", "temperature_fahrenheit", "wind_speed_mph"]].values.tolist() == [
        ["New York", 50.0, 11.2],
        ["Tokyo", 59.0, 6.7],
        ["London", 53.6, 8.9],
    ]


def test_turns_negative_zero_into_zero():
    report = build_report([reading(TOKYO, -0.0, 50, 0)])

    assert str(report.loc[0, "temperature_celsius"]) == "0.0"


def test_builds_an_empty_report_with_every_column():
    report = build_report([])

    assert report.empty
    assert "temperature_fahrenheit" in report.columns


@pytest.mark.parametrize(
    ("metric", "ascending", "expected"),
    [
        (Metric.TEMPERATURE, False, ["Tokyo", "London", "New York"]),
        (Metric.HUMIDITY, True, ["Tokyo", "London", "New York"]),
        (Metric.WIND_SPEED, False, ["New York", "London", "Tokyo"]),
    ],
)
def test_ranks_cities_by_a_metric(readings, metric, ascending, expected):
    ranked = rank_cities(build_report(readings), metric, ascending=ascending)

    assert ranked["city"].tolist() == expected
    assert ranked["rank"].tolist() == [1, 2, 3]


def test_keeps_only_the_top_cities(readings):
    ranked = rank_cities(build_report(readings), Metric.TEMPERATURE, limit=1)

    assert ranked["city"].tolist() == ["Tokyo"]


def test_breaks_ties_by_city_name(readings):
    tied = [reading(r.city, 20, 50, 1) for r in readings]

    ranked = rank_cities(build_report(tied), Metric.TEMPERATURE)

    assert ranked["city"].tolist() == ["London", "New York", "Tokyo"]


def test_exports_the_exercise_csv_format(readings):
    csv = to_csv(rank_cities(build_report(readings), Metric.TEMPERATURE))

    assert csv.splitlines() == [
        "City,Temperature (C),Temperature (F),Humidity (%),Wind Speed (m/s),Wind Speed (mph)",
        "Tokyo,15.0,59.0,60.0,3.0,6.7",
        "London,12.0,53.6,70.0,4.0,8.9",
        "New York,10.0,50.0,80.0,5.0,11.2",
    ]


def test_csv_of_an_empty_report_has_only_the_header():
    assert to_csv(build_report([])).strip() == (
        "City,Temperature (C),Temperature (F),Humidity (%),Wind Speed (m/s),Wind Speed (mph)"
    )


def test_report_is_a_dataframe(readings):
    assert isinstance(build_report(readings), pd.DataFrame)
