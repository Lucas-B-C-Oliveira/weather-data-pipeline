import pytest

from tests.conftest import TOKYO, reading
from weather.export.csv import to_csv, to_text_table
from weather.process.report import (
    Metric,
    ReportRow,
    build_report,
    celsius_to_fahrenheit,
    mps_to_mph,
    rank_cities,
)

CSV_HEADER = "City,Temperature (C),Temperature (F),Humidity (%),Wind Speed (m/s),Wind Speed (mph)"


@pytest.mark.parametrize(("celsius", "fahrenheit"), [(10, 50), (12, 53.6), (-40, -40)])
def test_converts_celsius_to_fahrenheit(celsius, fahrenheit):
    assert celsius_to_fahrenheit(celsius) == pytest.approx(fahrenheit)


def test_converts_meters_per_second_to_mph():
    assert round(mps_to_mph(5), 1) == 11.2


def test_converts_units_like_the_exercise_example(readings):
    rows = build_report(readings)

    assert [(r.city, r.temperature_fahrenheit, r.wind_speed_mph) for r in rows] == [
        ("New York", 50.0, 11.2),
        ("Tokyo", 59.0, 6.7),
        ("London", 53.6, 8.9),
    ]


def test_returns_plain_rows_not_a_dataframe(readings):
    (row, *_) = build_report(readings)

    assert isinstance(row, ReportRow)
    assert type(row.temperature_celsius) is float
    assert row.rank is None


def test_turns_negative_zero_into_zero():
    (row,) = build_report([reading(TOKYO, -0.0, 50, 0)])

    assert str(row.temperature_celsius) == "0.0"


def test_builds_an_empty_report():
    assert build_report([]) == []
    assert rank_cities([], Metric.TEMPERATURE) == []


@pytest.mark.parametrize(
    ("metric", "ascending", "expected"),
    [
        (Metric.TEMPERATURE, False, ["Tokyo", "London", "New York"]),
        (Metric.HUMIDITY, True, ["Tokyo", "London", "New York"]),
        (Metric.WIND_SPEED, False, ["New York", "London", "Tokyo"]),
    ],
)
def test_ranks_cities_by_a_metric(readings, metric, ascending, expected):
    rows = rank_cities(readings, metric, ascending=ascending)

    assert [r.city for r in rows] == expected
    assert [r.rank for r in rows] == [1, 2, 3]


def test_keeps_only_the_top_cities(readings):
    assert [r.city for r in rank_cities(readings, Metric.TEMPERATURE, limit=1)] == ["Tokyo"]


def test_breaks_ties_by_city_name(readings):
    tied = [reading(r.city, 20, 50, 1) for r in readings]

    assert [r.city for r in rank_cities(tied, Metric.TEMPERATURE)] == [
        "London",
        "New York",
        "Tokyo",
    ]


def test_exports_the_exercise_csv_format(readings):
    assert to_csv(rank_cities(readings, Metric.TEMPERATURE)).splitlines() == [
        CSV_HEADER,
        "Tokyo,15.0,59.0,60.0,3.0,6.7",
        "London,12.0,53.6,70.0,4.0,8.9",
        "New York,10.0,50.0,80.0,5.0,11.2",
    ]


def test_csv_of_an_empty_report_has_only_the_header():
    assert to_csv([]).strip() == CSV_HEADER


def test_prints_the_same_table_for_a_terminal(readings):
    table = to_text_table(rank_cities(readings, Metric.TEMPERATURE))

    assert table.splitlines()[1].split() == ["Tokyo", "15.0", "59.0", "60.0", "3.0", "6.7"]
