"""The city list attached to the exercise. A run that names no city collects these."""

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

_DEFAULT_CITIES_BY_NAME = {city.name.casefold(): city for city in DEFAULT_CITIES}


def find_default_city(name: str) -> City | None:
    """Return the predefined city with this name, ignoring case, so it needs no geocoding."""
    return _DEFAULT_CITIES_BY_NAME.get(name.strip().casefold())
