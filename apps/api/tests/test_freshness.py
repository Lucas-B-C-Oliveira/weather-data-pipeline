from datetime import timedelta

import pytest

from tests.conftest import OBSERVED_AT
from weather.process.freshness import Freshness, age_minutes, freshness


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (timedelta(minutes=0), Freshness.FRESH),
        (timedelta(minutes=30), Freshness.FRESH),
        (timedelta(minutes=31), Freshness.AGEING),
        (timedelta(hours=3), Freshness.AGEING),
        (timedelta(hours=3, minutes=1), Freshness.STALE),
    ],
)
def test_a_reading_goes_from_fresh_to_stale_as_it_ages(age, expected):
    assert freshness(OBSERVED_AT, OBSERVED_AT + age) is expected


def test_counts_whole_minutes_and_never_a_negative_age():
    assert age_minutes(OBSERVED_AT, OBSERVED_AT + timedelta(minutes=5, seconds=59)) == 5
    assert age_minutes(OBSERVED_AT, OBSERVED_AT - timedelta(minutes=2)) == 0
