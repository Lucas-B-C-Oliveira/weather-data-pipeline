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


def test_a_call_spends_its_weight_and_fractions_add_up_exactly():
    budget = CallBudget([Quota(1, 60, "per minute")], clock=lambda: 0.0)

    for _ in range(10):
        budget.spend(0.1)  # ten floats of 0.1 sum to 0.9999999999999999, or to 1 when exact

    with pytest.raises(QuotaExhaustedError, match="Quota of 1 calls per minute spent"):
        budget.spend(0.1)


def test_a_call_that_does_not_fit_counts_nothing():
    clock = FakeClock()
    clock.now = 0
    budget = CallBudget([Quota(10, 60, "per minute"), Quota(12, 3600, "per hour")], clock.time)

    budget.spend(9)
    with pytest.raises(QuotaExhaustedError, match="10 calls per minute spent"):
        budget.spend(2)

    clock.now = 61
    budget.spend(3)  # the refused call of 2 never reached the hour: 9 + 3 fits in 12
    with pytest.raises(QuotaExhaustedError, match="12 calls per hour spent"):
        budget.spend(0.5)


def test_says_when_a_heavy_call_will_fit():
    clock = FakeClock()
    clock.now = 0
    budget = CallBudget([Quota(10, 60, "per minute")], clock.time)
    budget.spend(4)
    clock.now = 20
    budget.spend(4)

    # 2 are free; a call of 5 needs the first 4 to leave the window, at 60 s.
    with pytest.raises(QuotaExhaustedError, match="possible in 40 s") as refused:
        budget.spend(5)
    # The same wait, as a number, for a caller to put in `Retry-After`.
    assert refused.value.retry_after_seconds == pytest.approx(40)


def test_a_call_heavier_than_a_whole_quota_is_refused_for_good():
    budget = CallBudget([Quota(599, 60, "per minute")])

    with pytest.raises(
        QuotaExhaustedError, match="weighing 600 exceeds the whole quota of 599"
    ) as refused:
        budget.spend(600)
    assert refused.value.retry_after_seconds is None


@pytest.mark.parametrize("weight", [0, -1, float("nan")])
def test_a_weight_must_be_positive(weight):
    with pytest.raises(ValueError, match="positive"):
        CallBudget([Quota(1, 60, "per minute")]).spend(weight)


@pytest.mark.parametrize(("calls", "per_seconds"), [(0, 60), (1, 0), (float("inf"), 60)])
def test_a_quota_must_be_positive(calls, per_seconds):
    with pytest.raises(ValueError, match="positive"):
        Quota(calls, per_seconds, "per minute")


def test_a_long_window_keeps_its_memory_bounded():
    clock = FakeClock()
    clock.now = 0
    budget = CallBudget([Quota(1_000_000, 1000, "per 1000 s")], clock.time)

    for _ in range(100_000):  # a call every 0.01 s: a hundred in each 0.1% of the window
        budget.spend()
        clock.now += 0.01

    (window,) = budget._windows
    assert len(window.entries) <= 1001
    assert window.spent == 100_000 * 1_000_000


def test_calls_that_share_an_entry_leave_the_window_with_the_latest_never_earlier():
    clock = FakeClock()
    clock.now = 0
    budget = CallBudget([Quota(3, 1000, "per 1000 s")], clock.time)  # entries of 1 s
    budget.spend()
    clock.now = 0.5
    budget.spend()

    clock.now = 1000.2  # the call at 0 has left, but its entry holds it until 1000.5
    with pytest.raises(QuotaExhaustedError, match="possible in 0 s"):
        budget.spend(2)

    clock.now = 1000.5
    budget.spend(3)
