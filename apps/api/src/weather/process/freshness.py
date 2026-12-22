"""How current a reading is: judged when it is read, not when it was collected.

A reading fresh when collected goes stale as time passes, while `quality` (checked once, at
collection) stays as it was. So every consumer gets its age at the moment it asks.
"""

from datetime import datetime, timedelta
from enum import StrEnum

# Open-Meteo refreshes "current" conditions every 15 minutes: two refreshes is still current.
FRESH_FOR = timedelta(minutes=30)
# Past this, the weather has likely changed: worth collecting again. The same limit as the
# collection-time check in `collect/quality.py`, and as the web app's badge.
AGEING_FOR = timedelta(hours=3)


class Freshness(StrEnum):
    FRESH = "fresh"
    AGEING = "ageing"
    STALE = "stale"


def age_minutes(observed_at: datetime, now: datetime) -> int:
    """Whole minutes since the observation; 0 for one stamped slightly in the future."""
    return max(0, int((now - observed_at).total_seconds() // 60))


def freshness(observed_at: datetime, now: datetime) -> Freshness:
    age = now - observed_at
    if age <= FRESH_FOR:
        return Freshness.FRESH
    if age <= AGEING_FOR:
        return Freshness.AGEING
    return Freshness.STALE
