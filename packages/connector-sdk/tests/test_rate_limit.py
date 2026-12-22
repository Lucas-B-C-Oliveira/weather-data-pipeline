import pytest

from connector_sdk import CallBudget, Quota, QuotaExhaustedError, RateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 3))
        self.now += seconds


def test_spaces_requests_to_the_allowed_rate():
    clock = FakeClock()
    limiter = RateLimiter(max_per_second=4, clock=clock.time, sleep=clock.sleep)

    for _ in range(3):
        limiter.wait()

    assert clock.slept == [0.25, 0.25]


def test_does_not_wait_after_a_quiet_period():
    clock = FakeClock()
    limiter = RateLimiter(max_per_second=4, clock=clock.time, sleep=clock.sleep)

    limiter.wait()
    clock.now += 10
    limiter.wait()

    assert clock.slept == []


def test_rejects_a_rate_that_is_not_positive():
    with pytest.raises(ValueError, match="positive"):
        RateLimiter(max_per_second=0)


def test_a_call_budget_enforces_every_window():
    clock = FakeClock()
    clock.now = 0
    budget = CallBudget([Quota(2, 60, "per minute"), Quota(3, 3600, "per hour")], clock=clock.time)

    budget.spend()
    budget.spend()
    with pytest.raises(
        QuotaExhaustedError, match=r"2 calls per minute spent; the next call is possible in 60 s"
    ):
        budget.spend()

    clock.now = 61  # a new minute, the same hour
    budget.spend()
    with pytest.raises(QuotaExhaustedError, match="3 calls per hour spent"):
        budget.spend()

    clock.now = 3601  # the first calls have left the hour
    budget.spend()
