"""The latest weather of each city: as JSON, as the exercise's CSV, and as charts."""

from typing import Annotated

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Response, status

from weather.api.dependencies import Repository
from weather.api.problems import problem_response
from weather.api.schemas import Order, RankedReading
from weather.charts import render_bar_chart
from weather.report import Metric, build_report, rank_cities, to_csv

router = APIRouter(prefix="/v1", tags=["Weather"])

OrderQuery = Annotated[
    Order, Query(description="`desc` puts the highest value first, `asc` the lowest.")
]
LimitQuery = Annotated[
    int | None, Query(ge=1, le=100, description="Keep only the first N cities after ranking.")
]
CitiesQuery = Annotated[
    list[str],
    Query(
        alias="city",
        description="Only these cities. Repeat it for more: `?city=Tokyo&city=Paris`.",
    ),
]


def _ranked_report(
    repository: Repository, metric: Metric, order: Order, limit: int | None, cities: list[str]
) -> pd.DataFrame:
    report = build_report(repository.latest_readings(cities))
    return rank_cities(report, metric, ascending=order is Order.ASC, limit=limit)


@router.get("/weather", summary="Rank the latest weather of each city")
def list_weather(
    repository: Repository,
    sort_by: Annotated[Metric, Query(description="The metric cities are ranked by.")] = (
        Metric.TEMPERATURE
    ),
    order: OrderQuery = Order.DESC,
    limit: LimitQuery = None,
    cities: CitiesQuery = [],  # noqa: B006 - FastAPI copies defaults, so this list is never shared
) -> list[RankedReading]:
    """The most recent reading of every city ever collected, ranked by one metric.

    Every reading carries `observed_at`, so how fresh it is stays visible. The list is empty until
    the first run: `POST /v1/runs`.
    """
    report = _ranked_report(repository, sort_by, order, limit, cities)
    return [RankedReading.model_validate(row) for row in report.to_dict("records")]


@router.get(
    "/weather.csv",
    summary="Download the weather as CSV",
    response_class=Response,
    responses={
        200: {
            "description": "`weather_data.csv`, with the columns of the exercise.",
            "content": {
                "text/csv": {
                    "example": "City,Temperature (C),Temperature (F),Humidity (%),"
                    "Wind Speed (m/s),Wind Speed (mph)\nTokyo,15.0,59.0,60.0,3.0,6.7\n"
                }
            },
        }
    },
)
def download_weather_csv(
    repository: Repository,
    sort_by: Annotated[Metric, Query(description="The metric rows are ranked by.")] = (
        Metric.TEMPERATURE
    ),
    order: OrderQuery = Order.DESC,
    limit: LimitQuery = None,
    cities: CitiesQuery = [],  # noqa: B006
) -> Response:
    """The same rows as `GET /v1/weather`, as the `weather_data.csv` file the exercise asks for."""
    report = _ranked_report(repository, sort_by, order, limit, cities)
    return Response(
        to_csv(report),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="weather_data.csv"'},
    )


@router.get(
    "/weather/charts/{metric}.png",
    summary="Chart one metric across cities",
    response_class=Response,
    responses={
        200: {"description": "A bar chart, one bar per city.", "content": {"image/png": {}}},
        404: problem_response(404, "No weather has been collected yet."),
    },
)
def render_weather_chart(
    repository: Repository,
    metric: Metric,
    order: OrderQuery = Order.DESC,
    limit: LimitQuery = None,
    cities: CitiesQuery = [],  # noqa: B006
) -> Response:
    """A PNG bar chart of `temperature`, `humidity` or `wind_speed`, ranked like the JSON."""
    report = _ranked_report(repository, metric, order, limit, cities)
    if report.empty:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No weather has been collected yet.")
    return Response(render_bar_chart(report, metric), media_type="image/png")
