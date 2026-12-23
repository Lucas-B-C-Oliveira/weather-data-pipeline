"""The exercise's city list, how a requested name is read, and the cities already known.

A name is not an identity: there are ten Cambridges and a dozen Springfields. Every city carries its
GeoNames id, and a request can say which one it means: "Springfield, Illinois", "Cambridge, US".
"""

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

from weather.models import City, CityNames

# The coordinates attached to the exercise, with the ids Open-Meteo's geocoding gives these
# cities (their GeoNames ids, as observed: Open-Meteo documents only a "Unique ID"), so a geocoded
# "Moskva" or "London, GB" is recognised as the same city. Their names alone find them: a request
# for "Paris" collects Paris, France, without geocoding.
DEFAULT_CITIES = tuple(
    City(*city, resolves_by_name=True)
    for city in (
        ("geonames:5128581", "New York", 40.7128, -74.0060, "US", "United States", "New York"),
        ("geonames:1850147", "Tokyo", 35.6895, 139.6917, "JP", "Japan", "Tokyo"),
        ("geonames:2643743", "London", 51.5074, -0.1278, "GB", "United Kingdom", "England"),
        ("geonames:2988507", "Paris", 48.8566, 2.3522, "FR", "France", "Île-de-France Region"),
        ("geonames:2950159", "Berlin", 52.5200, 13.4050, "DE", "Germany", "State of Berlin"),
        ("geonames:2147714", "Sydney", -33.8688, 151.2093, "AU", "Australia", "New South Wales"),
        ("geonames:1275339", "Mumbai", 19.0760, 72.8777, "IN", "India", "Maharashtra"),
        ("geonames:3369157", "Cape Town", -33.9249, 18.4241, "ZA", "South Africa", "Western Cape"),
        ("geonames:524901", "Moscow", 55.7558, 37.6173, "RU", "Russia", "Moscow"),
        (
            "geonames:3451190",
            "Rio de Janeiro",
            -22.9068,
            -43.1729,
            "BR",
            "Brazil",
            "Rio de Janeiro",
        ),
    )
)


def city_names(*known: Iterable[City]) -> CityNames:
    """The naming rule (`CityNames`) over the predefined cities and these."""
    return CityNames([*DEFAULT_CITIES, *(city for cities in known for city in cities)])


# How people in the United States qualify a city: "Springfield, IL". GeoNames names the state.
US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "Washington, D.C.",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}  # fmt: skip

# A city stored before ids existed (`legacy:<name>`) is a place a run resolves, by the same name,
# within this distance: a geocoder's centre and stored coordinates differ by a few kilometres. The
# first run that resolves that place and stores its weather moves the history to its GeoNames id.
SAME_CITY_KM = 25

EARTH_RADIUS_KM = 6371


# Open-Meteo's geocoding: "Empty and single-character searches return no results"
# (open-meteo.com/en/docs/geocoding-api). A shorter name is refused before any call.
MIN_NAME_LENGTH = 2


# Control characters (Cc: NUL, tab, newline, DEL, the C1 range) and lone surrogates (Cs, half of
# a UTF-16 pair, not a character at all). None belongs in a name, and PostgreSQL stores neither:
# "the character with code zero (sometimes called NUL) cannot be stored", jsonb "rejects \u0000"
# (postgresql.org/docs/current/datatype-character.html, datatype-json.html), and a surrogate has
# no UTF-8 encoding to store.
UNSTORABLE_CATEGORIES = frozenset({"Cc", "Cs"})


def has_unstorable_characters(text: str | None) -> bool:
    """Whether the text holds a control character or a lone surrogate (`UNSTORABLE_CATEGORIES`)."""
    return text is not None and any(
        unicodedata.category(char) in UNSTORABLE_CATEGORIES for char in text
    )


def storable(text: str) -> str:
    """The text with each control character or lone surrogate replaced by U+FFFD (the Unicode
    replacement character): for text this project writes down but did not choose, such as an
    upstream error's message in a failure reason."""
    return "".join(
        "\ufffd" if unicodedata.category(char) in UNSTORABLE_CATEGORIES else char for char in text
    )


def checked_text(text: str) -> str:
    """The text, if it holds no control character or lone surrogate."""
    if has_unstorable_characters(text):
        raise ValueError(
            "Control characters (such as NUL or a line break) and lone surrogates are not allowed."
        )
    return text


def checked_city_name(text: str) -> str:
    """The text, if `checked_text` accepts it and its name (before any comma) has at least
    `MIN_NAME_LENGTH` characters."""
    checked_text(text)
    if len(CityQuery.parse(text).name) < MIN_NAME_LENGTH:
        raise ValueError(
            f"A city name needs at least {MIN_NAME_LENGTH} characters before any comma: "
            '"Springfield", "Springfield, IL".'
        )
    return text


def geonames_id(geonames: int) -> str:
    return f"geonames:{geonames}"


def normalize(text: str) -> str:
    """Case, accents and surrounding spaces ignored: "  SÃO paulo " reads as "sao paulo"."""
    decomposed = unicodedata.normalize("NFKD", text.strip().casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


@dataclass(frozen=True, slots=True)
class GeocoderSearch:
    """One search: a name, narrowed by a region or country, in one country or all."""

    name: str
    qualifier: str | None = None
    country_code: str | None = None


@dataclass(frozen=True, slots=True)
class CityQuery:
    """A requested city: "Springfield, Illinois, US" is the name plus what narrows it down."""

    text: str
    name: str
    qualifiers: tuple[str, ...] = ()

    @classmethod
    def parse(cls, text: str) -> CityQuery:
        name, *qualifiers = (part.strip() for part in text.split(","))
        return cls(text.strip(), name, tuple(q for q in qualifiers if q))

    def names(self, city: City) -> bool:
        """Whether the city bears the name asked, case and accents aside: "spring" names Spring,
        Texas, not Springs, which Open-Meteo's prefix matching also finds."""
        return normalize(city.name) == normalize(self.name)

    def found_by_name_alone(self, city: City) -> bool:
        """Whether this query, a bare name that is the city's own, found the city: what
        `City.resolves_by_name` records."""
        return not self.qualifiers and self.names(city)

    def searches(self) -> list[GeocoderSearch]:
        """The geocoder searches for this query, in order, until one finds a place that fits.

        Open-Meteo's geocoding narrows a name by one country or first-level area after a comma
        ("Springfield, Vermont", "Cambridge, US"; it "must match exactly":
        open-meteo.com/en/docs/geocoding-api), and reads US state codes too ("Springfield, VT",
        checked live). So the first search sends the first qualifier with the name. A two-letter
        code it reads as a US state is not a country there ("Haifa, IL" finds nothing in
        Illinois), and some country codes it ignores ("São Paulo, BR" finds nothing): the second
        search sends the code as `countryCode`, "for unambiguous country-code filtering". Any
        further qualifier is checked on the results (`matches`).
        """
        if not self.qualifiers:
            return [GeocoderSearch(self.name)]
        code = next((q for q in self.qualifiers if len(q) == 2 and q.isalpha()), None)  # noqa: PLR2004
        texts = [q for q in self.qualifiers if q != code]
        first = GeocoderSearch(self.name, qualifier=texts[0] if texts else code)
        if code is None:
            return [first]
        in_country = GeocoderSearch(
            self.name, qualifier=texts[0] if texts else None, country_code=code.upper()
        )
        return [first, in_country]

    def matches(self, city: City) -> bool:
        """Every qualifier names the city's country (code or name) or region ("Illinois" fits
        "State of Illinois")."""
        return all(_qualifies(normalize(qualifier), city) for qualifier in self.qualifiers)


def _qualifies(qualifier: str, city: City) -> bool:
    exact = {normalize(value) for value in (city.country_code, city.country) if value}
    region = f" {normalize(city.region)} " if city.region else ""
    state = US_STATES.get(qualifier.upper()) if city.country_code == "US" else None
    return (
        qualifier in exact
        or f" {qualifier} " in region
        or (state is not None and region.strip() == normalize(state))
    )


class CityDirectory:
    """Cities already known (the predefined ones, then those collected before), by id and name."""

    def __init__(self, cities: Iterable[City]) -> None:
        # GeoNames id -> the legacy id it replaces, for the cities geocoded so far.
        self.supersedes: dict[str, str] = {}
        self._by_id: dict[str, City] = {}
        for city in cities:
            self._by_id.setdefault(city.id, city)

    def predefined(self, query: CityQuery) -> City | None:
        """A predefined city named without qualifiers: "tokyo" needs no geocoding."""
        if query.qualifiers:
            return None
        name = normalize(query.name)
        return next((c for c in DEFAULT_CITIES if normalize(c.name) == name), None)

    def known(self, query: CityQuery) -> list[City]:
        """The known cities the query fits, for when the geocoder cannot be reached."""
        name = normalize(query.name)
        return [
            city
            for city in self._by_id.values()
            if normalize(city.name) == name and query.matches(city)
        ]

    def canonical(self, city: City, requested_name: str | None = None) -> City:
        """The known city this resolved place is, or the place itself when it is new.

        Same id: the known city (a predefined one keeps the exercise's coordinates). A legacy city
        nearby, named like the place or like the request, is this place too, whether the place is
        new, known or predefined: it is recorded in `supersedes`, so its stored history moves to
        the GeoNames id, with the region and country it was stored without.
        """
        resolved = self._by_id.get(city.id, city)
        names = {normalize(city.name), *([normalize(requested_name)] if requested_name else [])}
        legacy = next(
            (
                known
                for known in self._by_id.values()
                if known.id.startswith("legacy:")
                and normalize(known.name) in names
                and distance_km(known, city) <= SAME_CITY_KM
            ),
            None,
        )
        if legacy:
            self.supersedes[resolved.id] = legacy.id
        return resolved


def distance_km(a: City, b: City) -> float:
    """Great-circle distance (haversine formula)."""
    lat_a, lat_b = radians(a.latitude), radians(b.latitude)
    half_dlat = (lat_b - lat_a) / 2
    half_dlon = radians(b.longitude - a.longitude) / 2
    h = sin(half_dlat) ** 2 + cos(lat_a) * cos(lat_b) * sin(half_dlon) ** 2
    # In [0, 1] exactly, as rounding may leave it a hair outside (-1.1e-16 for a point and its
    # antipode), where sqrt or asin would raise "math domain error".
    h = min(max(h, 0.0), 1.0)
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))
