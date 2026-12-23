"""Server-side rate limits on what spends Open-Meteo's quota: collections and place searches.

A collection geocodes each name that is not predefined (one search, or two when a two-letter code
such as "Haifa, IL" fits nothing as a state or region and is tried again as a country) and fetches
the forecast of every city found in one request; a place search is one or two geocoding searches the
same way. Open-Meteo's free tier allows fewer than 600 calls a minute, 5,000 an hour and 10,000 a
day (open-meteo.com/en/terms), and weighs a request: one for several cities counts as several calls
("the number of locations is now a factor",
openmeteo.substack.com/p/weather-data-for-multiple-locations). The connector keeps its own count of
that quota; these limits keep the callers of this API from spending it all. Current conditions are
model values for 15-minute steps, so a burst of collections brings nothing new anyway.

A request that is refused before it starts collecting or searching takes no slot: one refused
as invalid (`422`), one that cannot be stored (the database is down, `503`), one the server is too
busy to start (`503`) and a `HEAD`. Once it starts, it keeps its slot even if no call goes out
(the connector's own count of Open-Meteo's quota can refuse every call before sending it). Reads
of our own database are not limited.

The limit is global, not per client: behind Docker or a proxy every caller can share one IP, so
a per-IP limit would be meaningless. Per-client limits belong to the gateway in production. The
count lives in this process; several API instances would keep it in a shared store instead.
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from typing import Annotated

from fastapi import Depends, Request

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

    def acquire(self) -> float:
        """Count one call, or raise `RateLimitedError` with how long to wait. Returns the slot,
        for `release`."""
        with self._lock:
            now = self._clock()
            self._refuse_if_full(now)
            self._calls.append(now)
            return now

    def release(self, slot: float) -> None:
        """Give a slot back: the call it was taken for never happened."""
        with self._lock, suppress(ValueError):
            self._calls.remove(slot)

    def check(self) -> None:
        """Raise `RateLimitedError` if a call now would be refused, without counting one."""
        with self._lock:
            self._refuse_if_full(self._clock())

    def _refuse_if_full(self, now: float) -> None:
        while self._calls and self._calls[0] <= now - self.window_seconds:
            self._calls.popleft()
        if len(self._calls) >= self.limit:
            wait = self._calls[0] + self.window_seconds - now
            raise RateLimitedError(
                f"At most {self.limit} {self.what} per minute, to spare Open-Meteo's quota. "
                f"Try again in {math.ceil(wait)} s.",
                retry_after_seconds=max(1, math.ceil(wait)),
            )


async def collection_run_limiter(request: Request) -> SlidingWindowLimiter:
    """The limiter of `POST /v1/collection-runs`. The route takes a slot itself, once the body is
    valid and before the database read, and gives it back if the run is refused (503) before
    Open-Meteo is called: a dependency would take it before the body is validated."""
    limiter: SlidingWindowLimiter = request.app.state.collection_run_limiter
    return limiter


async def location_search_limiter(request: Request) -> SlidingWindowLimiter:
    """The limiter of `GET /v1/locations`, taken by the route once the query is known valid."""
    limiter: SlidingWindowLimiter = request.app.state.location_search_limiter
    return limiter


CollectionRunLimiter = Annotated[SlidingWindowLimiter, Depends(collection_run_limiter)]
LocationSearchLimiter = Annotated[SlidingWindowLimiter, Depends(location_search_limiter)]
