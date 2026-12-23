"""Threads of their own for the routes that block for long: Open-Meteo calls and chart drawing.

FastAPI runs a plain `def` route in AnyIO's worker threads, 40 by default and shared by every
route ("The default AnyIO worker thread limiter has a value of 40":
anyio.readthedocs.io/en/stable/threads.html). A hung Open-Meteo, or a burst of chart requests,
would hold them all, and `/health` and the reads of our own database would wait behind it. So
those routes are `async def` and run their blocking work through `anyio.to_thread.run_sync`
with a `CapacityLimiter` of their own: past it, they wait among themselves, and the shared
threads are not held while they call Open-Meteo or draw. One shared-thread step remains for
charts: the city names (`Names`, a database read) are resolved before the chart route runs.
"""

import math
from collections.abc import Callable
from typing import Annotated

from anyio import CapacityLimiter, move_on_after, to_thread
from fastapi import Depends, Request
from starlette.datastructures import State

from weather.errors import ServiceBusyError

# Collections and place searches waiting on Open-Meteo at once. The connector sends it one or a
# few requests at a time anyway, and collections are limited per minute: more threads would only
# wait longer in its queue. Well below the 40 shared ones.
OPEN_METEO_THREADS = 8
# Charts drawn at once. matplotlib draws one at a time in the process (`charts` holds a lock),
# so a second thread only waits for the first: two keep the next chart ready to start.
CHART_THREADS = 2


def install_bulkheads(state: State) -> None:
    """One limiter of each kind per app (not per process: tests build many apps)."""
    state.open_meteo_threads = CapacityLimiter(OPEN_METEO_THREADS)
    state.chart_threads = CapacityLimiter(CHART_THREADS)


async def _open_meteo_threads(request: Request) -> CapacityLimiter:
    limiter: CapacityLimiter = request.app.state.open_meteo_threads
    return limiter


async def _chart_threads(request: Request) -> CapacityLimiter:
    limiter: CapacityLimiter = request.app.state.chart_threads
    return limiter


OpenMeteoThreads = Annotated[CapacityLimiter, Depends(_open_meteo_threads)]
ChartThreads = Annotated[CapacityLimiter, Depends(_chart_threads)]


# A request waits at most this long for one of its limiter's threads before it is refused (`503`
# with `Retry-After`): a queue that only grows helps no one, and a run that started late could
# outlast the server's shutdown window (see `run_budget_seconds` in `weather.api.app`).
QUEUE_SECONDS = 5

# The threads of a request that already holds one of its limiter's tokens: no second count.
_ALREADY_COUNTED = CapacityLimiter(math.inf)


async def run_in[T](
    limiter: CapacityLimiter, work: Callable[[], T], *, queue_seconds: float | None = None
) -> T:
    """`work`, which blocks, in one of the limiter's threads; past `queue_seconds` waiting for
    one, `ServiceBusyError`. Only the wait is limited: once the work runs, it finishes."""
    if queue_seconds is None:
        return await to_thread.run_sync(work, limiter=limiter)
    with move_on_after(queue_seconds) as waited:
        await limiter.acquire()
    if waited.cancelled_caught:
        raise ServiceBusyError(
            "Every thread for this is busy. Try again shortly.",
            retry_after_seconds=math.ceil(queue_seconds),
        )
    try:
        return await to_thread.run_sync(work, limiter=_ALREADY_COUNTED)
    finally:
        limiter.release()
