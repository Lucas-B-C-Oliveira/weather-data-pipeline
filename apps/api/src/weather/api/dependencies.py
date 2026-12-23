"""Dependencies the routes receive. They come from `app.state`, filled on start-up.

Tests replace them with `app.dependency_overrides`, so no route ever builds its own collaborators.

Those that only read `app.state` or the clock are `async def`: FastAPI runs a plain `def`
dependency in its thread pool (fastapi.tiangolo.com/async/#dependencies), a needless hop for a
lookup. Those that query the database stay `def`, so they never block the event loop.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, cast

from fastapi import Depends, Request, Response

from weather.attribution import LINK_HEADER
from weather.collect.cities import city_names
from weather.collect.collector import WeatherCollector
from weather.collect.ports import Geocoder
from weather.models import CityNames
from weather.storage.repository import WeatherRepository


async def get_repository(request: Request) -> WeatherRepository:
    return cast(WeatherRepository, request.app.state.repository)


async def get_collector(request: Request) -> WeatherCollector:
    return cast(WeatherCollector, request.app.state.collector)


async def get_geocoder(request: Request) -> Geocoder:
    return cast(Geocoder, request.app.state.geocoder)


Repository = Annotated[WeatherRepository, Depends(get_repository)]
Collector = Annotated[WeatherCollector, Depends(get_collector)]
GeocoderDep = Annotated[Geocoder, Depends(get_geocoder)]


async def get_clock() -> Callable[[], datetime]:
    """The time a reading's age is measured against: now, in UTC."""
    return lambda: datetime.now(UTC)


Clock = Annotated[Callable[[], datetime], Depends(get_clock)]


async def credit_the_data(response: Response) -> None:
    """The data's credit and licence (`weather.attribution.LINK_HEADER`) on the answer of a route
    whose answer carries weather or location data. A route that returns its own `Response` (a
    CSV, a chart, a `HEAD`) sets the header itself: FastAPI adds a dependency's headers only to
    the answer it builds."""
    response.headers["Link"] = LINK_HEADER


def known_city_names(repository: WeatherRepository) -> CityNames:
    """How every city is named in an answer: the rule of `CityNames` over every known city (the
    predefined ones and every one stored), so a city reads the same in every route and file."""
    return city_names(repository.known_cities())


def get_city_names(repository: Repository) -> CityNames:
    return known_city_names(repository)


Names = Annotated[CityNames, Depends(get_city_names)]
