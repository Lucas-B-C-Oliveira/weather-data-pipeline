import re
from datetime import UTC, datetime, timedelta, timezone

import pytest

from file_naming import generate_file_name

AT = datetime(2026, 12, 22, 15, 30, 45, tzinfo=UTC)


def test_follows_the_naming_rule():
    name = generate_file_name(
        "weather-chart", "humidity-ranked-asc", "png", at=AT, random_id="k3f9x2"
    )

    assert name == "weather-chart_2026-12-22_15-30-45_humidity-ranked-asc_k3f9x2.png"


def test_writes_the_time_in_utc():
    brasilia = timezone(timedelta(hours=-3))

    name = generate_file_name("f", "a", "csv", at=AT.astimezone(brasilia), random_id="x")

    assert "_2026-12-22_15-30-45_" in name


def test_makes_every_part_safe_for_any_file_system():
    name = generate_file_name(
        "Weather CSV", "Ranked by: Humidity (asc)", ".CSV", at=AT, random_id="Ab1"
    )

    assert name == "weather-csv_2026-12-22_15-30-45_ranked-by-humidity-asc_ab1.csv"


def test_gives_each_file_a_different_random_id():
    names = {generate_file_name("f", "a", "csv", at=AT) for _ in range(50)}

    assert len(names) == 50
    assert all(re.fullmatch(r"f_2026-12-22_15-30-45_a_[a-z0-9]{6}\.csv", name) for name in names)


def test_rejects_a_part_with_nothing_usable():
    with pytest.raises(ValueError, match="letters or digits"):
        generate_file_name("!!!", "a", "csv")
