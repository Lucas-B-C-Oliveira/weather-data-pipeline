"""Client-side rate limiting: never send requests faster, or more often, than the API allows."""

import math
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from connector_sdk.errors import QuotaExhaustedError

# Weights are counted in millionths, as whole numbers: sums of floats drift, and a budget that
# drifts would refuse a call it should allow, or allow one it should refuse.
_SCALE = 1_000_000


class RateLimiter:
    """Spaces requests at least `1 / max_per_second` apart, across threads."""

    def __init__(
        self,
        max_per_second: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_per_second <= 0:
            raise ValueError("max_per_second must be positive")
        self._interval = 1 / max_per_second
        self._clock = clock
        self._sleep = sleep
        self._next_slot = 0.0
        self._lock = threading.Lock()

    def wait(self, within: float | None = None) -> bool:
        """Block until the next request may go out, and say True. With `within`, only if that
        turn comes within so many seconds: otherwise False at once, the turn left to others."""
        with self._lock:
            now = self._clock()
            delay = self._next_slot - now
            if within is not None and delay > within:
                return False
            self._next_slot = max(now, self._next_slot) + self._interval
        if delay > 0:
            self._sleep(delay)
        return True


@dataclass(frozen=True, slots=True)
class Quota:
    """At most `calls` in any `per_seconds`: 5000 calls per 3600 s.

    `calls` may be fractional: APIs that weigh calls (a request for much data counting as several)
    count in fractions too.
    """

    calls: float
    per_seconds: float
    name: str  # "per hour", for the message when it is spent

    def __post_init__(self) -> None:
        if not (math.isfinite(self.calls) and self.calls > 0):
            raise ValueError("calls must be a positive number")
        if not (math.isfinite(self.per_seconds) and self.per_seconds > 0):
            raise ValueError("per_seconds must be a positive number")


# Calls closer together than this fraction of a window share one entry, so a month's window holds
# about a thousand entries, not one per call. A shared entry leaves the window with its latest
# call: the budget may hold weight up to 0.1% of the window longer, never shorter.
_ENTRIES_PER_WINDOW = 1000


class _Window:
    """One quota's spending: entries of [first call, latest call, weight], oldest first."""

    def __init__(self, quota: Quota) -> None:
        self.quota = quota
        self.limit = round(quota.calls * _SCALE)
        self.spent = 0
        self.entries: deque[list[float]] = deque()
        self._grain = quota.per_seconds / _ENTRIES_PER_WINDOW

    def forget_before(self, now: float) -> None:
        while self.entries and self.entries[0][1] <= now - self.quota.per_seconds:
            self.spent -= int(self.entries.popleft()[2])

    def add(self, units: int, now: float) -> None:
        self.spent += units
        last = self.entries[-1] if self.entries else None
        if last is not None and now - last[0] < self._grain:
            last[1] = now
            last[2] += units
        else:
            self.entries.append([now, now, units])

    def free_in(self, units: int, now: float) -> float:
        """Seconds until enough of the window's calls leave it for `units` to fit."""
        excess = self.spent + units - self.limit
        for _, latest, spent in self.entries:
            excess -= int(spent)
            if excess <= 0:
                return latest + self.quota.per_seconds - now
        return math.inf


class CallBudget:
    """An API's quotas (per minute, hour, day...) counted on this side, across threads.

    A call over any quota is refused before it is sent (`QuotaExhaustedError`): waiting an hour
    inside a request helps no one, and the API would refuse it or block the client anyway. A call
    can weigh more than one (`spend(weight)`), for APIs that count a big request as several. The
    count lives in this process's memory, at most about a thousand entries per quota: other
    processes calling from the same address, or a restart, are not counted.
    """

    def __init__(
        self, quotas: Sequence[Quota], clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._windows = tuple(_Window(quota) for quota in quotas)
        self._clock = clock
        self._lock = threading.Lock()

    def spend(self, weight: float = 1.0) -> None:
        """Count a call of `weight`, or raise `QuotaExhaustedError` if it does not fit in every
        quota. A refused call counts nothing."""
        if not (math.isfinite(weight) and weight > 0):
            raise ValueError("weight must be a positive number")
        units = round(weight * _SCALE)
        with self._lock:
            now = self._clock()
            for window in self._windows:
                window.forget_before(now)
                if units > window.limit:
                    raise QuotaExhaustedError(
                        f"A call weighing {_number(weight)} exceeds the whole quota of "
                        f"{_number(window.quota.calls)} calls {window.quota.name}"
                    )
                if window.spent + units > window.limit:
                    free_in = window.free_in(units, now)
                    raise QuotaExhaustedError(
                        f"Quota of {_number(window.quota.calls)} calls {window.quota.name} spent; "
                        f"the next call is possible in {free_in:.0f} s",
                        retry_after_seconds=free_in,
                    )
            for window in self._windows:
                window.add(units, now)


def _number(value: float) -> str:
    """`9,999`, or `1.5` for a fraction."""
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,}"
