"""Server-side rate limits on what spends Open-Meteo's quota: collections and place searches.

Every `POST /v1/collection-runs` and every `GET /v1/locations` calls Open-Meteo, whose free tier
allows 600 calls a minute, 5,000 an hour and 10,000 a day; and current weather refreshes only
every 15 minutes, so a burst of collections brings nothing new. Every other read only touches our
database and is not limited.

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
        self,
        limit: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        what: str = "collections",
    ) -> None:
        if limit < 1 or window_seconds <= 0:
            raise ValueError("limit and window_seconds must be positive")
        self.limit = limit
        self.what = what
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
                    f"At most {self.limit} {self.what} per minute, to spare Open-Meteo's quota. "
                    f"Try again in {math.ceil(wait)} s.",
                    retry_after_seconds=max(1, math.ceil(wait)),
                )
            self._calls.append(now)


def limit_collection_runs(request: Request) -> None:
    """Route dependency of `POST /v1/collection-runs`."""
    limiter: SlidingWindowLimiter = request.app.state.collection_run_limiter
    limiter.acquire()


def limit_location_searches(request: Request) -> None:
    """Route dependency of `GET /v1/locations`."""
    limiter: SlidingWindowLimiter = request.app.state.location_search_limiter
    limiter.acquire()
