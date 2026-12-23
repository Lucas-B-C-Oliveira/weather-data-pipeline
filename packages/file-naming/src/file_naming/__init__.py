"""One naming rule for every generated file, so any file says where it came from and when.

    <function>_<YYYY-MM-DD>_<HH-MM-SS>_<action>_<id>.<extension>
    weather-chart_2026-12-22_15-30-45_humidity-ranked-asc_k3f9x2.png

- function: what produced the file, such as `weather-csv` or `weather-chart`.
- date and time: when, in UTC. `-` separates the time because `:` is not allowed on Windows.
- action: what the file holds, such as `temperature-ranked-desc`.
- id: 6 random characters (36^6, about 2 billion), so two files made in the same second
  practically never collide.

Every part is lower-cased and reduced to letters, digits and `-`, so names are safe on any system.
"""

import re
import secrets
import string
from datetime import UTC, datetime

ID_LENGTH = 6
_ID_ALPHABET = string.ascii_lowercase + string.digits
_UNSAFE = re.compile(r"[^a-z0-9]+")


def generate_file_name(
    function: str,
    action: str,
    extension: str,
    *,
    at: datetime | None = None,
    random_id: str | None = None,
) -> str:
    """Build a file name. `at` and `random_id` exist for tests; leave them out otherwise."""
    moment = (at or datetime.now(UTC)).astimezone(UTC)
    file_id = random_id or "".join(secrets.choice(_ID_ALPHABET) for _ in range(ID_LENGTH))
    parts = [
        _slug(function),
        moment.strftime("%Y-%m-%d"),
        moment.strftime("%H-%M-%S"),
        _slug(action),
        _slug(file_id),
    ]
    if not all(parts):
        raise ValueError("function, action and id must contain letters or digits")
    return f"{'_'.join(parts)}.{_slug(extension)}"


def _slug(text: str) -> str:
    """`Temperature Ranked (desc)` → `temperature-ranked-desc`."""
    return _UNSAFE.sub("-", text.lower()).strip("-")


__all__ = ["generate_file_name"]
