"""The latest weather of each city: as JSON, as the exercise's CSV, and as charts."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Annotated

from charts import ImageFormat
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from file_naming import generate_file_name

from weather.api.bulkhead import QUEUE_SECONDS, ChartThreads, run_in
from weather.api.dependencies import Clock, Names, Repository
from weather.api.parameters import CitiesQuery, CityIdsQuery
from weather.api.problems import DATABASE_UNAVAILABLE_RESPONSE, problem_response
from weather.api.schemas import Order, RankedReading
from weather.attribution import LINK_HEADER
from weather.export import charts as weather_charts
from weather.export.csv import to_csv
from weather.models import MAX_CLOCK_SKEW
from weather.process.report import (
    Metric,
    ReportRow,
    TemperatureUnit,
    Units,
    WindSpeedUnit,
    rank_cities,
)

# A chart's bars when the request sets no `limit`: the first of the ranking. Every city ever
# collected (a thousand) would draw for seconds under matplotlib's lock, and no one reads it.
CHART_BARS = 50

router = APIRouter(prefix="/v1", tags=["Weather"], responses={503: DATABASE_UNAVAILABLE_RESPONSE})

NO_READINGS = (
    "No reading to chart: collect first (`POST /v1/collection-runs`), "
    "or check `city` and `city_id`."
)

OrderQuery = Annotated[
    Order, Query(description="`desc` puts the highest value first, `asc` the lowest.")
]
LimitQuery = Annotated[
    int | None, Query(ge=1, le=100, description="Keep only the first N cities after ranking.")
]
# Ten years: far past any reading worth ranking, and well inside what a timedelta can hold.
MAX_AGE_MINUTES = 10 * 365 * 24 * 60
MaxAgeQuery = Annotated[
    int | None,
    Query(
        ge=1,
        le=MAX_AGE_MINUTES,
        description="Only readings whose `observed_at` is at most this many minutes ago: `180` "
        "leaves out the stale ones, so cities collected hours apart are not ranked as if "
        "together.",
    ),
]


async def units_query(
    temperature_unit: Annotated[
        TemperatureUnit,
        Query(description="`celsius`, `fahrenheit` or `both` (Open-Meteo's names)."),
    ] = TemperatureUnit.BOTH,
    wind_speed_unit: Annotated[
        WindSpeedUnit,
        Query(description="`ms` (metres per second), `mph` or `both` (Open-Meteo's names)."),
    ] = WindSpeedUnit.BOTH,
) -> Units:
    """The units a CSV or a chart shows. A chart bar holds one value: `both` draws °C and m/s."""
    return Units(temperature_unit, wind_speed_unit)


UnitsQuery = Annotated[Units, Depends(units_query)]


@dataclass(frozen=True, slots=True)
class RankingFilter:
    """How every representation of the weather is ordered and trimmed."""

    order: Order
    limit: int | None
    cities: list[str]
    city_ids: list[str]
    max_age: timedelta | None
    # The moment readings are aged against, the same for every row of one answer.
    now: datetime


async def ranking_filter(  # noqa: PLR0913, PLR0917 - each one is part of the HTTP interface
    clock: Clock,
    order: OrderQuery = Order.DESC,
    limit: LimitQuery = None,
    cities: CitiesQuery = [],  # noqa: B006 - FastAPI copies defaults, so this list is never shared
    city_ids: CityIdsQuery = [],  # noqa: B006
    max_age_minutes: MaxAgeQuery = None,
) -> RankingFilter:
    max_age = timedelta(minutes=max_age_minutes) if max_age_minutes else None
    return RankingFilter(order, limit, cities, city_ids, max_age, clock())


Filter = Annotated[RankingFilter, Depends(ranking_filter)]


def _ranked_rows(
    repository: Repository, names: Names, metric: Metric, ranking: RankingFilter
) -> list[ReportRow]:
    # A reading stamped further ahead than clocks disagree (a source's bad clock) never becomes
    # a city's latest: it would hide every correct reading after it. It stays in the history,
    # flagged by its quality check.
    readings = repository.latest_readings(
        ranking.cities, ranking.city_ids, not_after=ranking.now + MAX_CLOCK_SKEW
    )
    if ranking.max_age is not None:
        oldest = ranking.now - ranking.max_age
        readings = [reading for reading in readings if reading.observed_at >= oldest]
    return rank_cities(
        readings,
        metric,
        name_of=names,
        ascending=ranking.order is Order.ASC,
        limit=ranking.limit,
    )


@router.get("/weather", summary="Rank the latest weather of each city")
def list_weather(
    response: Response,
    repository: Repository,
    names: Names,
    ranking: Filter,
    sort_by: Annotated[
        Metric, Query(description="The metric cities are ranked by.")
    ] = Metric.TEMPERATURE,
) -> list[RankedReading]:
    """The most recent reading of every city ever collected, ranked by one metric.

    Cities are collected at different times, so one ranking can mix readings minutes and hours
    old. Each one carries its `freshness`, judged now; `max_age_minutes` keeps only the recent
    ones, for a ranking that compares like with like. The list is empty until the first run:
    `POST /v1/collection-runs`.
    """
    rows = _ranked_rows(repository, names, sort_by, ranking)
    response.headers["Link"] = LINK_HEADER  # the data's credit and licence
    return [RankedReading.from_report_row(row, ranking.now) for row in rows]


@router.get(
    "/weather.csv",
    summary="Download the weather as CSV",
    response_class=Response,
    responses={
        200: {
            "description": "The exercise's CSV columns, plus the time each row's values are valid "
            "for (`Valid At (UTC)`). Saved as "
            "`weather-csv_<date>_<time>_<metric>-ranked-<order>_<id>.csv`.",
            "content": {
                "text/csv": {
                    "example": "City,Temperature (C),Temperature (F),Humidity (%),"
                    "Wind Speed (m/s),Wind Speed (mph),Valid At (UTC)\n"
                    "Tokyo,15.0,59.0,60,3.0,6.7,2026-12-22T12:00:00Z\n"
                }
            },
        }
    },
)
def download_weather_csv(
    repository: Repository,
    names: Names,
    ranking: Filter,
    units: UnitsQuery,
    sort_by: Annotated[
        Metric, Query(description="The metric rows are ranked by.")
    ] = Metric.TEMPERATURE,
) -> Response:
    """The same rows as `GET /v1/weather`, as the `weather_data.csv` file the exercise asks for.

    By default it has the exercise's six columns, then `Valid At (UTC)`: cities collected at
    different times are never mistaken for one moment. Ask for one unit
    (`temperature_unit=fahrenheit`, `wind_speed_unit=ms`) to keep only its column.
    """
    rows = _ranked_rows(repository, names, sort_by, ranking)
    file_name = generate_file_name("weather-csv", f"{sort_by}-ranked-{ranking.order}", "csv")
    return Response(
        to_csv(rows, units),
        media_type="text/csv",
        # The data's credit and licence: the file keeps the exercise's columns, with no row
        # added (CSV readers such as pandas would read one as data).
        headers={"Content-Disposition": f'attachment; filename="{file_name}"', "Link": LINK_HEADER},
    )


@router.get(
    "/weather/charts/{metric}.{chart_format}",
    summary="Chart one metric across cities",
    response_class=Response,
    responses={
        200: {
            "description": "A bar chart, one bar per city, coloured by its value: `png` is an "
            "image, `svg` a scalable plot that stays sharp at any size.",
            "content": {"image/png": {}, "image/svg+xml": {}},
        },
        404: problem_response(404, NO_READINGS),
        503: problem_response(
            503,
            "Every thread for this is busy. Try again shortly.",
            headers={
                "Retry-After": {
                    "description": "Seconds to wait before asking again.",
                    "schema": {"type": "integer", "example": 5},
                }
            },
        ),
    },
)
async def render_weather_chart(  # noqa: PLR0913, PLR0917 - each one is part of the HTTP interface
    repository: Repository,
    names: Names,
    chart_threads: ChartThreads,
    metric: Metric,
    chart_format: ImageFormat,
    ranking: Filter,
    units: UnitsQuery,
    theme: Annotated[
        weather_charts.ChartTheme,
        Query(description="The page the chart sits on: `dark` or `light` colours around the bars."),
    ] = weather_charts.ChartTheme.DARK,
) -> Response:
    """A bar chart of `temperature`, `humidity` or `wind_speed`, ranked like the JSON: the first
    50 cities of the ranking unless `limit` asks for another number (up to 100), since a bar per
    city ever collected would be unreadable and slow to draw.

    Drawn by the `charts` package (matplotlib today). Ask for `.png` (image) or `.svg` (plot):
    `/v1/weather/charts/temperature.png`, `/v1/weather/charts/humidity.svg`. A city whose
    reading is more than 3 hours old has its age in its label ("Paris · 17 h old"), explained
    under the chart; `max_age_minutes=180` leaves such cities out. Drawn in threads of
    their own (`api/bulkhead.py`): a burst of charts does not hold the shared threads while
    drawing, though each one first reads the city names on a shared thread.
    A chart that cannot start drawing within 5 s is refused (`503`, with `Retry-After`).
    """
    bars = replace(ranking, limit=ranking.limit or CHART_BARS)

    def draw() -> bytes | None:
        rows = _ranked_rows(repository, names, metric, bars)
        if not rows:
            return None
        renderer = weather_charts.RENDERERS[theme]
        return weather_charts.render_weather_chart(
            rows, metric, chart_format, renderer=renderer, units=units, now=bars.now
        )

    image = await run_in(chart_threads, draw, queue_seconds=QUEUE_SECONDS)
    if image is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_READINGS)
    file_name = generate_file_name(
        "weather-chart", f"{metric}-ranked-{ranking.order}", chart_format
    )
    return Response(
        image,
        media_type=chart_format.media_type,
        # `inline` shows the chart; the name is what a browser saves it as.
        headers={"Content-Disposition": f'inline; filename="{file_name}"', "Link": LINK_HEADER},
    )
