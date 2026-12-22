from dataclasses import replace

import pytest

from weather_pipeline.processing import CITY, REPORT_COLUMNS, Metric, build_report, rank_cities


def test_report_matches_the_example_in_the_exercise(readings):
    report = build_report(readings)

    assert list(report.columns) == REPORT_COLUMNS
    assert report.to_numpy().tolist() == [
        ["New York", 10, 50.0, 80, 5, 11.2],
        ["Tokyo", 15, 59.0, 60, 3, 6.7],
        ["London", 12, 53.6, 70, 4, 8.9],
    ]


@pytest.mark.parametrize(
    ("metric", "ascending", "expected"),
    [
        (Metric.TEMPERATURE, False, ["Tokyo", "London", "New York"]),
        (Metric.HUMIDITY, True, ["Tokyo", "London", "New York"]),
        (Metric.WIND, False, ["New York", "London", "Tokyo"]),
    ],
)
def test_ranks_cities_by_metric(readings, metric, ascending, expected):
    ranked = rank_cities(build_report(readings), metric, ascending=ascending)

    assert ranked[CITY].tolist() == expected


def test_top_keeps_only_the_first_cities(readings):
    ranked = rank_cities(build_report(readings), Metric.TEMPERATURE, top=1)

    assert ranked[CITY].tolist() == ["Tokyo"]


def test_negative_zero_is_exported_as_zero(readings):
    freezing = [replace(readings[0], temperature_c=-0.0)]

    report = build_report(freezing)

    assert report.to_csv(index=False).splitlines()[1].startswith("New York,0.0,32.0,")
