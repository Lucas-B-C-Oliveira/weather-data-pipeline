"""Collection: turn requested names into places, then fetch their current weather."""

import logging
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from fractions import Fraction

from connector_sdk import ConnectorError, UpstreamUnavailableError

from weather.collect.cities import (
    DEFAULT_CITIES,
    CityDirectory,
    CityQuery,
    GeocoderSearch,
    normalize,
    storable,
)
from weather.collect.ports import Geocoder, WeatherProvider
from weather.models import City, CityFailure, CityResolution, Collection

logger = logging.getLogger(__name__)

# Places asked of the geocoder per search: enough for the alternatives shown with the chosen one,
# and for the qualifier check to keep some when the geocoder returns a place that does not fit.
CANDIDATES = 10
MAX_ALTERNATIVES = 4
# Open-Meteo matches a name of three or more characters by prefix ("Two characters match an exact
# name. Three or more use normalized prefix matching": open-meteo.com/en/docs/geocoding-api), so
# its first result may bear a longer name: "Spring" gives Springs, South Africa, before Spring,
# Texas. A place bearing exactly the name asked is preferred when it has at least this share of
# that first result's population. Checked live (2026-12-23): Spring, Texas has 29 % of Springs'
# (preferred); Washington, Pennsylvania has 2 % of Washington D.C.'s (not preferred); the hamlet
# Frankfurt in Bavaria, and Springfield, New Jersey, have no population recorded (Frankfurt am
# Main and Springfield Township stay first). Strictly preferring the exact name would take those.
# A fraction, not a float: compared exactly with whole populations of any size (a float product
# overflows past about 1e308).
EXACT_NAME_MIN_SHARE = Fraction(1, 10)


@dataclass
class TimeLimit:
    """The time a collection may spend: past it, no new call to Open-Meteo starts.

    A call already started ends within the connector's own per-call deadline, so a collection
    lasts at most this plus one call's deadline (see `apps/api/Dockerfile` for how that fits
    in the server's shutdown window).
    """

    seconds: float
    clock: Callable[[], float] = time.monotonic
    started: float = field(init=False)

    def __post_init__(self) -> None:
        self.started = self.clock()

    def spent(self) -> bool:
        return self.clock() - self.started >= self.seconds

    @property
    def reason(self) -> str:
        return f"Not collected: the run's {self.seconds:g} s were spent"


class _OutOfTimeError(Exception):
    pass


class WeatherCollector:
    def __init__(
        self,
        provider: WeatherProvider,
        geocoder: Geocoder,
        known_cities: Callable[[], Iterable[City]] = tuple,
    ) -> None:
        """`known_cities` gives the cities collected before, besides the predefined ones."""
        self._provider = provider
        self._geocoder = geocoder
        self._known_cities = known_cities

    def collect(
        self,
        city_names: Sequence[str] = (),
        *,
        time_limit: TimeLimit | None = None,
        known: Iterable[City] | None = None,
    ) -> Collection:
        """Collect the named cities, or the predefined ones when no name is given.

        Never raises for a bad city or an unavailable API: every problem becomes a failure, so the
        caller always gets a complete account of what happened. With a `time_limit`, a name not
        yet located, or the weather not yet fetched, when it is spent fails with that reason.
        `known`, when the caller already read them, stands for the cities collected before.
        """
        before = self._known_cities() if known is None else known
        directory = CityDirectory([*DEFAULT_CITIES, *before])
        if city_names:
            resolutions, failures = self._resolve(city_names, directory, time_limit)
        else:
            resolutions = [CityResolution(c.name, directory.canonical(c)) for c in DEFAULT_CITIES]
            failures = []
        # One place requested twice ("Tokyo", "tokyo") is collected once.
        cities: dict[str, City] = {}
        for resolution in resolutions:
            cities.setdefault(resolution.city.id, resolution.city)
        if not cities:
            return Collection(failures=failures, resolutions=resolutions)
        if time_limit and time_limit.spent():
            return Collection(
                failures=[
                    *failures,
                    *(CityFailure(c.label, time_limit.reason) for c in cities.values()),
                ],
                resolutions=resolutions,
            )

        try:
            fetched = self._provider.fetch_current(list(cities.values()))
        except ConnectorError as error:
            _log("weather", error)
            return Collection(
                failures=[
                    *failures,
                    *(CityFailure(c.label, storable(str(error))) for c in cities.values()),
                ],
                resolutions=resolutions,
            )
        # Each reading is of the city as resolved: its id, its name, and whether that name alone
        # finds it, whatever the provider echoes back.
        readings = [
            replace(reading, city=cities[reading.city.id])
            for reading in fetched.readings
            if reading.city.id in cities
        ]
        collected = {reading.city.id for reading in readings}
        return Collection(
            readings,
            [*failures, *fetched.failures],
            resolutions,
            {new: old for new, old in directory.supersedes.items() if new in collected},
        )

    def _resolve(
        self, names: Sequence[str], directory: CityDirectory, time_limit: TimeLimit | None
    ) -> tuple[list[CityResolution], list[CityFailure]]:
        geocoding = _Geocoding(self._geocoder, time_limit)
        resolutions: list[CityResolution] = []
        failures: list[CityFailure] = []
        for name in names:
            outcome = self._resolve_one(CityQuery.parse(name), directory, geocoding)
            if isinstance(outcome, CityResolution):
                resolutions.append(outcome)
            else:
                failures.append(outcome)
        return resolutions, failures

    @staticmethod
    def _resolve_one(
        query: CityQuery, directory: CityDirectory, geocoding: _Geocoding
    ) -> CityResolution | CityFailure:
        """The place for the query, and the others it could mean.

        A predefined name needs no geocoding. Any other is geocoded with its qualifiers (see
        `CityQuery.searches`: one search, or two for a two-letter code), and Open-Meteo's first
        result that fits them is collected, unless a place bearing exactly the name asked is
        preferred (`exact_name_first`); the rest are alternatives. The qualifiers are checked here
        too, since the geocoder may return a place that does not fit them all. A city found from
        its own name alone is marked so (`resolves_by_name`); one found only through a qualifier
        is not, as its name alone would find another, nor one bearing another name ("Spri" found
        Springfield), so every view names it with its region and country, unless its own name
        already finds it (a predefined city, or one collected by its own name).
        """
        if city := directory.predefined(query):
            return CityResolution(query.text, directory.canonical(city, query.name))
        try:
            places, fitting = search_fitting(query, geocoding.search)
        except _OutOfTimeError as spent:
            return CityFailure(query.text, str(spent))
        except ConnectorError as error:
            # Without the geocoder, a city collected before can still be collected, if one fits.
            known = directory.known(query)
            if len(known) == 1:
                return CityResolution(query.text, known[0])
            return CityFailure(query.text, storable(str(error)))

        candidates = _known_or_new(fitting, directory, query)
        if not candidates:
            return CityFailure(query.text, _not_found(query, places))
        chosen, *others = candidates
        if query.found_by_name_alone(chosen):
            chosen = replace(chosen, resolves_by_name=True)
        return CityResolution(query.text, chosen, tuple(others[:MAX_ALTERNATIVES]))


class _Geocoding:
    """The geocoder for one run (the collector itself is shared by concurrent runs).

    One search per name, qualifier and country: "Springfield" asked twice is searched once. Once the
    geocoder is unreachable (its retries spent), every other name fails at once with the same
    reason, instead of each one waiting through retries of its own.
    """

    def __init__(self, geocoder: Geocoder, time_limit: TimeLimit | None = None) -> None:
        self._geocoder = geocoder
        self._time_limit = time_limit
        self._searches: dict[tuple[str, str, str | None], list[City]] = {}
        self._down: UpstreamUnavailableError | None = None

    def search(self, search: GeocoderSearch) -> list[City]:
        if self._down:
            raise self._down
        key = (normalize(search.name), normalize(search.qualifier or ""), search.country_code)
        if key not in self._searches:
            if self._time_limit and self._time_limit.spent():
                raise _OutOfTimeError(self._time_limit.reason)
            try:
                self._searches[key] = self._geocoder.search(
                    search.name, CANDIDATES, search.country_code, qualifier=search.qualifier
                )
            except ConnectorError as error:
                _log("geocoding", error)
                if isinstance(error, UpstreamUnavailableError):
                    self._down = error
                raise
        return self._searches[key]


def _log(service: str, error: ConnectorError) -> None:
    """The failure in the server's log, with what the API answered: its status and the start of
    its body (`ConnectorError.body_excerpt`, kept out of the failure's public text)."""
    logger.warning(
        "Open-Meteo %s failed: %s (status %s, answer %r)",
        service,
        error,
        error.status,
        error.body_excerpt,
    )


def search_fitting(
    query: CityQuery, search: Callable[[GeocoderSearch], list[City]]
) -> tuple[list[City], list[City]]:
    """Run the query's searches until one finds places its qualifiers fit.

    Returns the last search's places, in Open-Meteo's order, and those of them that fit, in that
    order too but for one: a place bearing exactly the name asked may go first
    (`exact_name_first`). A run and `GET /v1/locations` both find places this way.
    """
    places: list[City] = []
    for each in query.searches():
        places = search(each)
        if fitting := [place for place in places if query.matches(place)]:
            return places, exact_name_first(query, fitting)
    return places, []


def exact_name_first(query: CityQuery, places: list[City]) -> list[City]:
    """The places, with the first one bearing exactly the name asked moved to the front when the
    first place bears another name and is not far larger (`EXACT_NAME_MIN_SHARE`). A population
    unknown, or not above zero, counts as no evidence: the place is not preferred for it."""
    if not places or query.names(places[0]):
        return places
    first = _known(places[0].population)
    for index, place in enumerate(places):
        size = _known(place.population)
        if query.names(place) and size and (not first or size >= EXACT_NAME_MIN_SHARE * first):
            return [place, *places[:index], *places[index + 1 :]]
    return places


def _known(population: int | None) -> int | None:
    return population if population and population > 0 else None


def _known_or_new(places: Sequence[City], directory: CityDirectory, query: CityQuery) -> list[City]:
    """The places as known cities when they are, without repeats, in their order."""
    cities: dict[str, City] = {}
    for place in places:
        city = directory.canonical(place, query.name)
        cities.setdefault(city.id, city)
    return list(cities.values())


def _not_found(query: CityQuery, places: Sequence[City]) -> str:
    if not query.qualifiers:
        return "City not found"
    missing = f"No {query.name} in {', '.join(query.qualifiers)}"
    if not places:
        return missing
    # The geocoder found places that do not fit every qualifier.
    return f"{missing}. Found: {'; '.join(place.label for place in places[:3])}"
