from datetime import timedelta

from tests.conftest import LONDON, OBSERVED_AT, TOKYO
from weather.collect.quality import find_issues


def issues(**overrides):
    facts = {
        "temperature_c": 15.0,
        "humidity_percent": 60.0,
        "wind_speed_mps": 3.0,
        "observed_at": OBSERVED_AT,
        "requested": TOKYO,
        "answered_for": TOKYO,
        "now": OBSERVED_AT + timedelta(minutes=5),
    }
    return find_issues(**{**facts, **overrides})


def test_finds_nothing_wrong_in_a_plausible_reading():
    assert issues() == []


def test_lists_every_problem_at_once():
    found = issues(humidity_percent=140, wind_speed_mps=-2, answered_for=LONDON)

    assert len(found) == 3


def test_describes_the_problem_in_plain_words():
    assert issues(temperature_c=-95) == [
        "Temperature -95 °C is outside the plausible range (-90 to 60 °C)"
    ]
