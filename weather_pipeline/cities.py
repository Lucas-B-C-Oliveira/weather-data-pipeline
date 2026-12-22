"""The predefined city list and the lookup of cities typed by the user."""

import logging
from collections.abc import Iterable

from weather_pipeline.connectors.base import Geocoder
from weather_pipeline.errors import WeatherPipelineError
from weather_pipeline.models import City

DEFAULT_CITIES = (
    City("New York", 40.7128, -74.0060),
    City("Tokyo", 35.6762, 139.6503),
    City("London", 51.5074, -0.1278),
    City("Paris", 48.8566, 2.3522),
    City("São Paulo", -23.5505, -46.6333),
    City("Sydney", -33.8688, 151.2093),
    City("Cairo", 30.0444, 31.2357),
    City("Mumbai", 19.0760, 72.8777),
    City("Toronto", 43.6532, -79.3832),
    City("Berlin", 52.5200, 13.4050),
    City("Cape Town", -33.9249, 18.4241),
    City("Mexico City", 19.4326, -99.1332),
)

logger = logging.getLogger(__name__)


def resolve_cities(names: Iterable[str], geocoder: Geocoder) -> list[City]:
    """Turn names into cities, geocoding only the unknown ones and skipping failures."""
    known_cities = {city.name.casefold(): city for city in DEFAULT_CITIES}
    resolved: dict[str, City] = {}

    for name in names:
        try:
            city = known_cities.get(name.casefold()) or geocoder.locate(name)
        except WeatherPipelineError as error:
            logger.warning("Skipping %s: %s", name, error)
            continue
        resolved[city.name] = city

    return list(resolved.values())
