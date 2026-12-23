from datetime import UTC, datetime, timedelta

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


def test_a_time_far_ahead_of_now_is_stale_not_fresh():
    now = datetime(2026, 12, 22, 12, tzinfo=UTC)

    assert freshness(now + timedelta(minutes=10), now) is Freshness.FRESH  # clocks disagree
    assert freshness(now + timedelta(hours=2), now) is Freshness.STALE
