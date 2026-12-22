"""Server-side rate limit: how often anyone may start a collection.

Every `POST /v1/collection-runs` spends Open-Meteo's quota, while Open-Meteo refreshes current
weather only every 15 minutes, so a burst of collections costs quota and brings nothing new.
Reads are not limited: they only touch our database.

The limit is global, not per client: behind Docker or a proxy every caller can share one IP, so
a per-IP limit would be meaningless. Per-client limits belong to the gateway in production. The
count lives in this process; several API instances would keep it in a shared store instead.
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import Request

from weather.errors import RateLimitedError


class SlidingWindowLimiter:
    """Allows at most `limit` calls in any window of `window_seconds`, across threads."""

    def __init__(
        self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if limit < 1 or window_seconds <= 0:
            raise ValueError("limit and window_seconds must be positive")
        self.limit = limit
        self.window_seconds = window_seconds
        self._clock = clock
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        """Count one call, or raise `RateLimitedError` with how long to wait."""
        with self._lock:
            now = self._clock()
            while self._calls and self._calls[0] <= now - self.window_seconds:
                self._calls.popleft()
            if len(self._calls) >= self.limit:
                wait = self._calls[0] + self.window_seconds - now
                raise RateLimitedError(
                    f"At most {self.limit} collections per minute, to spare Open-Meteo's quota. "
                    f"Try again in {math.ceil(wait)} s.",
                    retry_after_seconds=max(1, math.ceil(wait)),
                )
            self._calls.append(now)


def limit_collection_runs(request: Request) -> None:
    """Route dependency of `POST /v1/collection-runs`."""
    limiter: SlidingWindowLimiter = request.app.state.collection_run_limiter
    limiter.acquire()
