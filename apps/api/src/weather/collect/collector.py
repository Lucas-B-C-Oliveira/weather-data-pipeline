"""Collection: turn requested names into places, then fetch their current weather."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace

from connector_sdk import ConnectorError, UpstreamUnavailableError

from weather.collect.cities import (
    DEFAULT_CITIES,
    CityDirectory,
    CityQuery,
    GeocoderSearch,
    normalize,
)
from weather.collect.ports import Geocoder, WeatherProvider
from weather.models import City, CityFailure, CityResolution, Collection

# Places asked of the geocoder per search: enough for the alternatives shown with the chosen one,
# and for the qualifier check to keep some when the geocoder returns a place that does not fit.
CANDIDATES = 10
MAX_ALTERNATIVES = 4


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

    def collect(self, city_names: Sequence[str] = ()) -> Collection:
        """Collect the named cities, or the predefined ones when no name is given.

        Never raises for a bad city or an unavailable API: every problem becomes a failure, so the
        caller always gets a complete account of what happened.
        """
        directory = CityDirectory([*DEFAULT_CITIES, *self._known_cities()])
        if city_names:
            resolutions, failures = self._resolve(city_names, directory)
        else:
            resolutions = [CityResolution(c.name, directory.canonical(c)) for c in DEFAULT_CITIES]
            failures = []
        # One place requested twice ("Tokyo", "tokyo") is collected once.
        cities: dict[str, City] = {}
        for resolution in resolutions:
            cities.setdefault(resolution.city.id, resolution.city)
        if not cities:
            return Collection(failures=failures, resolutions=resolutions)

        try:
            fetched = self._provider.fetch_current(list(cities.values()))
        except ConnectorError as error:
            return Collection(
                failures=[*failures, *(CityFailure(c.label, str(error)) for c in cities.values())],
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
        self, names: Sequence[str], directory: CityDirectory
    ) -> tuple[list[CityResolution], list[CityFailure]]:
        geocoding = _Geocoding(self._geocoder)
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
        result that fits them is collected; the rest are alternatives. The qualifiers are checked
        here too, since the geocoder may return a place that does not fit them all. A city found
        from its name alone is marked so (`resolves_by_name`); one found only through a qualifier
        is not, as its name alone would find another.
        """
        if city := directory.predefined(query):
            return CityResolution(query.text, directory.canonical(city, query.name))
        try:
            places, fitting = search_fitting(query, geocoding.search)
        except ConnectorError as error:
            # Without the geocoder, a city collected before can still be collected, if one fits.
            known = directory.known(query)
            if len(known) == 1:
                return CityResolution(query.text, known[0])
            return CityFailure(query.text, str(error))

        candidates = _known_or_new(fitting, directory, query)
        if not candidates:
            return CityFailure(query.text, _not_found(query, places))
        chosen, *others = candidates
        if not query.qualifiers:
            chosen = replace(chosen, resolves_by_name=True)
        return CityResolution(query.text, chosen, tuple(others[:MAX_ALTERNATIVES]))


class _Geocoding:
    """The geocoder for one run (the collector itself is shared by concurrent runs).

    One search per name and country: "Springfield" and "Springfield, Ohio" share it. Once the
    geocoder is unreachable (its retries spent), every other name fails at once with the same
    reason, instead of each one waiting through retries of its own.
    """

    def __init__(self, geocoder: Geocoder) -> None:
        self._geocoder = geocoder
        self._searches: dict[tuple[str, str, str | None], list[City]] = {}
        self._down: UpstreamUnavailableError | None = None

    def search(self, search: GeocoderSearch) -> list[City]:
        if self._down:
            raise self._down
        key = (normalize(search.name), normalize(search.qualifier or ""), search.country_code)
        if key not in self._searches:
            try:
                self._searches[key] = self._geocoder.search(
                    search.name, CANDIDATES, search.country_code, qualifier=search.qualifier
                )
            except UpstreamUnavailableError as error:
                self._down = error
                raise
        return self._searches[key]


def search_fitting(
    query: CityQuery, search: Callable[[GeocoderSearch], list[City]]
) -> tuple[list[City], list[City]]:
    """Run the query's searches until one finds places its qualifiers fit.

    Returns the last search's places, in Open-Meteo's order, and those of them that fit. A run and
    `GET /v1/locations` both find places this way.
    """
    places: list[City] = []
    for each in query.searches():
        places = search(each)
        if fitting := [place for place in places if query.matches(place)]:
            return places, fitting
    return places, []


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
