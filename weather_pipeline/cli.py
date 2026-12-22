"""Command-line entry point: wires the pieces together and writes the output files."""

import argparse
import logging
from pathlib import Path

from weather_pipeline.charts import render_bar_chart
from weather_pipeline.cities import DEFAULT_CITIES, resolve_cities
from weather_pipeline.config import Settings
from weather_pipeline.connectors.open_meteo import OpenMeteoGeocoder, OpenMeteoWeatherConnector
from weather_pipeline.errors import WeatherPipelineError
from weather_pipeline.http_client import JsonHttpClient
from weather_pipeline.pipeline import WeatherPipeline
from weather_pipeline.processing import Metric, rank_cities
from weather_pipeline.storage import WeatherHistory, export_csv

CSV_FILENAME = "weather_data.csv"

logger = logging.getLogger(__name__)


def main() -> int:
    """Run the pipeline and return the process exit code."""
    arguments = _parse_arguments()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        _run(arguments, Settings())
    except WeatherPipelineError as error:
        logger.error("%s", error)
        return 1
    return 0


def _run(arguments: argparse.Namespace, settings: Settings) -> None:
    http_client = JsonHttpClient(settings.request_timeout_seconds, settings.max_retries)
    pipeline = WeatherPipeline(
        connector=OpenMeteoWeatherConnector(http_client),
        history=WeatherHistory(settings.database_path),
    )
    cities = (
        resolve_cities(arguments.cities, OpenMeteoGeocoder(http_client))
        if arguments.cities
        else DEFAULT_CITIES
    )

    metric: Metric = arguments.rank_by
    report = rank_cities(
        pipeline.run(cities), metric, ascending=arguments.ascending, top=arguments.top
    )
    print(report.to_string(index=False))

    csv_path = settings.output_dir / CSV_FILENAME
    export_csv(report, csv_path)
    chart_path = settings.output_dir / f"{metric}.png"
    chart_path.write_bytes(render_bar_chart(report, metric))
    _log_saved_files(csv_path, chart_path)


def _log_saved_files(*paths: Path) -> None:
    for path in paths:
        logger.info("Saved %s", path)


def _parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="weather-pipeline",
        description="Collect current weather, process it and export it to CSV.",
    )
    parser.add_argument(
        "--cities",
        nargs="+",
        metavar="CITY",
        help='city names, quoted if they have spaces: --cities Lisbon "New York" '
        f"(default: a predefined list of {len(DEFAULT_CITIES)} cities)",
    )
    parser.add_argument(
        "--rank-by",
        type=Metric,
        choices=list(Metric),
        default=Metric.TEMPERATURE,
        help="metric used to rank and chart the cities (default: %(default)s)",
    )
    parser.add_argument("--ascending", action="store_true", help="rank from lowest to highest")
    parser.add_argument(
        "--top", type=_positive_int, metavar="N", help="keep only the first N ranked cities"
    )
    return parser.parse_args()


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number
