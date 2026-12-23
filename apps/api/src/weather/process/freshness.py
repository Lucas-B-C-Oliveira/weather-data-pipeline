"""How current a reading is: judged when it is read, not when it was collected.

A reading fresh when collected goes stale as time passes, while `quality` (checked once, at
collection) stays as it was. So every consumer gets its age at the moment it asks.
"""

from datetime import datetime, timedelta
from enum import StrEnum

from weather.models import MAX_CLOCK_SKEW

# Open-Meteo's current values are model data, stamped (observed, not documented: see
# `collect/quality.py`) with the latest 15-minute step at or before the request. Up to 30 minutes
# old, a reading is from that step or the one before it: fresh.
FRESH_FOR = timedelta(minutes=30)
# Past this, the weather has likely changed, and the models behind it have been re-run (every 1
# to 6 hours): worth collecting again. The same limit as the collection-time check in
# `collect/quality.py`, and as the web app's badge.
AGEING_FOR = timedelta(hours=3)


class Freshness(StrEnum):
    FRESH = "fresh"
    AGEING = "ageing"
    STALE = "stale"


def age_minutes(observed_at: datetime, now: datetime) -> int:
    """Whole minutes since the time the values are valid for; 0 for one slightly in the future."""
    return max(0, int((now - observed_at).total_seconds() // 60))


def freshness(observed_at: datetime, now: datetime) -> Freshness:
    """`stale` too for a time further ahead of now than clocks disagree (`MAX_CLOCK_SKEW`): a
    reading stamped in the future is not current, whatever its age reads as."""
    age = now - observed_at
    if age < -MAX_CLOCK_SKEW:
        return Freshness.STALE
    if age <= FRESH_FOR:
        return Freshness.FRESH
    if age <= AGEING_FOR:
        return Freshness.AGEING
    return Freshness.STALE
