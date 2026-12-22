"""Query parameters shared by several routes, so they read and behave the same everywhere."""

from typing import Annotated

from fastapi import Query

CitiesQuery = Annotated[
    list[str],
    Query(
        alias="city",
        description="Only the cities with these names, in any case; every namesake matches (see "
        "`city_id`). Repeat it for more: `?city=Tokyo&city=Paris`.",
    ),
]
OffsetQuery = Annotated[int, Query(ge=0, description="Items to skip, for the next page.")]

CityIdsQuery = Annotated[
    list[str],
    Query(
        alias="city_id",
        description="Only these cities, by id (`geonames:4250542`): the way to pick one of "
        "several namesakes. Combines with `city`.",
    ),
]
