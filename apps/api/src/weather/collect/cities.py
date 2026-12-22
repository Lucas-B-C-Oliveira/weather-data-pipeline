"""The city list attached to the exercise, and the lookup of cities already known."""

from collections.abc import Iterable
from math import asin, cos, radians, sin, sqrt

from weather.models import City

DEFAULT_CITIES = (
    City("New York", 40.7128, -74.0060, "US"),
    City("Tokyo", 35.6895, 139.6917, "JP"),
    City("London", 51.5074, -0.1278, "GB"),
    City("Paris", 48.8566, 2.3522, "FR"),
    City("Berlin", 52.5200, 13.4050, "DE"),
    City("Sydney", -33.8688, 151.2093, "AU"),
    City("Mumbai", 19.0760, 72.8777, "IN"),
    City("Cape Town", -33.9249, 18.4241, "ZA"),
    City("Moscow", 55.7558, 37.6173, "RU"),
    City("Rio de Janeiro", -22.9068, -43.1729, "BR"),
)

# Two places closer than this are the same city: a geocoder's centre and the exercise's
# coordinates for one city differ by a few kilometres, while distinct cities are much further apart.
SAME_CITY_KM = 25

EARTH_RADIUS_KM = 6371


class CityDirectory:
    """Cities already known, so a city is never collected twice under two names or coordinates."""

    def __init__(self, cities: Iterable[City]) -> None:
        self._cities: dict[str, City] = {}
        for city in cities:
            self._cities.setdefault(city.name.casefold(), city)

    def find(self, name: str) -> City | None:
        """The known city with this name, ignoring case and surrounding spaces."""
        return self._cities.get(name.strip().casefold())

    def same_place_as(self, city: City) -> City:
        """The known city at the same place, or this city when it is new."""
        nearest = min(
            self._cities.values(), key=lambda known: distance_km(known, city), default=None
        )
        if nearest is not None and distance_km(nearest, city) <= SAME_CITY_KM:
            return nearest
        return city


def distance_km(a: City, b: City) -> float:
    """Great-circle distance (haversine formula)."""
    lat_a, lat_b = radians(a.latitude), radians(b.latitude)
    half_dlat = (lat_b - lat_a) / 2
    half_dlon = radians(b.longitude - a.longitude) / 2
    h = sin(half_dlat) ** 2 + cos(lat_a) * cos(lat_b) * sin(half_dlon) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))
