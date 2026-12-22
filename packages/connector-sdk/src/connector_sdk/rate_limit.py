"""Client-side rate limiting: never send requests faster, or more often, than the API allows."""

import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from connector_sdk.errors import QuotaExhaustedError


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

    def wait(self) -> None:
        """Block until the next request may go out."""
        with self._lock:
            now = self._clock()
            delay = self._next_slot - now
            self._next_slot = max(now, self._next_slot) + self._interval
        if delay > 0:
            self._sleep(delay)


@dataclass(frozen=True, slots=True)
class Quota:
    """At most `calls` in any `per_seconds`: 5000 calls per 3600 s."""

    calls: int
    per_seconds: float
    name: str  # "per hour", for the message when it is spent


class CallBudget:
    """An API's quotas (per minute, hour, day...) counted on this side, across threads.

    A call over any quota is refused before it is sent (`QuotaExhaustedError`): waiting an hour
    inside a request helps no one, and the API would refuse it or block the client anyway. The count
    lives in this process's memory: other processes calling from the same address, or a restart,
    are not counted.
    """

    def __init__(
        self, quotas: Sequence[Quota], clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._quotas = tuple(quotas)
        self._clock = clock
        # Each call's time, kept as long as the longest window needs it.
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def spend(self) -> None:
        """Count one call, or raise `QuotaExhaustedError` if any quota is spent."""
        with self._lock:
            now = self._clock()
            longest = max((q.per_seconds for q in self._quotas), default=0)
            while self._calls and self._calls[0] <= now - longest:
                self._calls.popleft()
            for quota in self._quotas:
                in_window = [t for t in self._calls if t > now - quota.per_seconds]
                if len(in_window) >= quota.calls:
                    free_in = in_window[0] + quota.per_seconds - now
                    raise QuotaExhaustedError(
                        f"Quota of {quota.calls} calls {quota.name} spent; "
                        f"the next call is possible in {free_in:.0f} s"
                    )
            self._calls.append(now)
