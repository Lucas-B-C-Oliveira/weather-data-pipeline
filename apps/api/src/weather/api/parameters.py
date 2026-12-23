"""Query parameters shared by several routes, so they read and behave the same everywhere."""

from typing import Annotated

from fastapi import Query
from pydantic import AfterValidator

from weather.collect.cities import checked_text

# No control character or lone surrogate (`checked_text`): PostgreSQL stores neither, and no name
# or id holds one (`422`).
Text = Annotated[str, AfterValidator(checked_text)]

CitiesQuery = Annotated[
    list[Text],
    Query(
        alias="city",
        description="Only the cities with these names, in any case; every namesake matches (see "
        "`city_id`). Repeat it for more: `?city=Tokyo&city=Paris`.",
    ),
]
# PostgreSQL's OFFSET is a bigint: a larger number is refused here (422), not by the database.
MAX_OFFSET = 2**63 - 1
OffsetQuery = Annotated[
    int, Query(ge=0, le=MAX_OFFSET, description="Items to skip, for the next page.")
]

CityIdsQuery = Annotated[
    list[Text],
    Query(
        alias="city_id",
        description="Only these cities, by id (`geonames:4250542`): the way to pick one of "
        "several namesakes. Combines with `city`.",
    ),
]
