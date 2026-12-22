"""Query parameters shared by several routes, so they read and behave the same everywhere."""

from typing import Annotated

from fastapi import Query

CitiesQuery = Annotated[
    list[str],
    Query(
        alias="city",
        description="Only these cities, in any case. Repeat it for more: `?city=Tokyo&city=Paris`.",
    ),
]
OffsetQuery = Annotated[int, Query(ge=0, description="Items to skip, for the next page.")]
