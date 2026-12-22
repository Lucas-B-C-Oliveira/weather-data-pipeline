"""Dependencies the routes receive. They come from `app.state`, filled on start-up.

Tests replace them with `app.dependency_overrides`, so no route ever builds its own collaborators.
"""

from typing import Annotated, cast

from fastapi import Depends, Request

from weather.collect.collector import WeatherCollector
from weather.collect.connectors.base import Geocoder
from weather.storage.repository import WeatherRepository


def get_repository(request: Request) -> WeatherRepository:
    return cast(WeatherRepository, request.app.state.repository)


def get_collector(request: Request) -> WeatherCollector:
    return cast(WeatherCollector, request.app.state.collector)


def get_geocoder(request: Request) -> Geocoder:
    return cast(Geocoder, request.app.state.geocoder)


Repository = Annotated[WeatherRepository, Depends(get_repository)]
Collector = Annotated[WeatherCollector, Depends(get_collector)]
GeocoderDep = Annotated[Geocoder, Depends(get_geocoder)]
