"""What the exercise's script says about a collection: which place each name became, and what
failed. Kept apart from `cli.py`, so the script itself reads as its four steps."""

from collections import Counter
from collections.abc import Sequence

from weather.collect.cities import CityQuery, normalize
from weather.models import City, CityFailure, CityResolution

# An outage that sinks every city is one line naming the first few, not one line per city.
SHOWN_PER_REASON = 3


def summarize_failures(failures: Sequence[CityFailure]) -> list[str]:
    """One line per reason: an outage that sinks every city is one line saying how many, not one
    identical line per city."""
    by_reason: dict[str, list[str]] = {}
    for failure in failures:
        by_reason.setdefault(failure.reason, []).append(failure.city)
    lines = []
    for reason, cities in by_reason.items():
        if len(cities) == 1:
            lines.append(f"Skipped {cities[0]}: {reason}")
        else:
            shown = ", ".join(city.split(",")[0] for city in cities[:SHOWN_PER_REASON])
            more = len(cities) - SHOWN_PER_REASON
            tail = f" and {more} more" if more > 0 else ""
            lines.append(f"Skipped {len(cities)} cities ({shown}{tail}): {reason}")
    return lines


def describe_resolution(resolution: CityResolution) -> str:
    """`Springfield → Springfield, Missouri, United States. Also: Illinois, US; Ohio, US. Name one
    as "Springfield, Illinois".`, so a namesake is never picked silently.

    The hint names an alternative in another region: one in the same region ("Springfield,
    New Jersey" found Springfield Township, then Springfield) would be found by the same request.
    """
    city = resolution.city
    text = f"{resolution.query} → {city.label}"
    asked = CityQuery.parse(resolution.query)
    if not asked.names(city):
        # Open-Meteo matches names by prefix: "Lond" finds London. Never silently.
        text += f' (named "{city.name}", not "{asked.name}")'

    if not resolution.alternatives:
        return text
    others = "; ".join(_alternative(other, city) for other in resolution.alternatives)
    areas = Counter(_area(other) for other in resolution.alternatives)
    example = next(
        (
            other
            for other in resolution.alternatives
            if _area(other) and _area(other) != _area(city) and areas[_area(other)] == 1
        ),
        None,
    )
    if example is None:
        return f"{text}. Also: {others}."
    return f'{text}. Also: {others}. Name one as "{example.name}, {_area(example)}".'


def _area(city: City) -> str | None:
    """What a qualifier names: the region, or the country when the region is unknown."""
    return city.region or city.country_code


def _alternative(other: City, chosen: City) -> str:
    """`Illinois, US`, or `Springfield Downtown, New Jersey, US` when its name differs too."""
    name = other.name if normalize(other.name) != normalize(chosen.name) else None
    return (
        ", ".join(part for part in (name, other.region, other.country_code) if part) or other.label
    )
