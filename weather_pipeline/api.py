"""HTTP API over the collected data. It only reads: the CLI is what collects.

Run it with `uvicorn weather_pipeline.api:app`.
"""

from typing import Annotated

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Response, status

from weather_pipeline.charts import render_bar_chart
from weather_pipeline.config import Settings
from weather_pipeline.models import WeatherReading
from weather_pipeline.processing import Metric, build_report
from weather_pipeline.storage import WeatherHistory

app = FastAPI(title="Weather Pipeline API")


def get_history() -> WeatherHistory:
    return WeatherHistory(Settings().database_path)


def get_latest_readings(
    history: Annotated[WeatherHistory, Depends(get_history)],
) -> list[WeatherReading]:
    readings = history.latest()
    if not readings:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "No weather data yet. Run `weather-pipeline` first."
        )
    return readings


LatestReadings = Annotated[list[WeatherReading], Depends(get_latest_readings)]


def get_report(readings: LatestReadings) -> pd.DataFrame:
    return build_report(readings)


Report = Annotated[pd.DataFrame, Depends(get_report)]


@app.get("/weather")
def read_weather(readings: LatestReadings) -> list[WeatherReading]:
    """Latest reading of each city, with the time it was observed."""
    return readings


@app.get("/weather.csv", response_class=Response)
def download_csv(report: Report) -> Response:
    """The same data as a CSV download."""
    return Response(
        report.to_csv(index=False),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="weather_data.csv"'},
    )


@app.get("/charts/{metric}.png", response_class=Response)
def read_chart(metric: Metric, report: Report) -> Response:
    """Bar chart of temperature, humidity or wind."""
    return Response(render_bar_chart(report, metric), media_type="image/png")
