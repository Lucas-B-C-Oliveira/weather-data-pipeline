"""The exercise's script: collect the current weather, display it and save it as CSV and PNG.

It needs no database: it talks to Open-Meteo and writes files.

    weather                                       # the 10 predefined cities, hottest first
    weather --cities Lisbon "New York" Nairobi    # any city, geocoded by name
    weather --sort-by humidity --order asc        # least humid first
    weather --sort-by wind_speed --limit 5        # the 5 windiest
"""

import argparse
import logging
from pathlib import Path

from file_naming import generate_file_name

from weather.collect.collector import WeatherCollector
from weather.collect.connectors.open_meteo import (
    OpenMeteoGeocoder,
    OpenMeteoWeatherProvider,
    create_http_client,
)
from weather.config import Settings
from weather.export.charts import render_bar_chart
from weather.export.csv import CSV_FILENAME, CSV_HEADERS, to_csv
from weather.process.report import Metric, build_report, rank_cities

logger = logging.getLogger("weather")


def main(argv: list[str] | None = None) -> int:
    """Run the script and return the process exit code: 1 when no city could be collected."""
    arguments = _parse_arguments(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    settings = Settings()
    http_client = create_http_client(settings.request_timeout_seconds, settings.max_retries)
    collector = WeatherCollector(
        OpenMeteoWeatherProvider(http_client), OpenMeteoGeocoder(http_client)
    )

    # a + b. Take the cities from the user (or the predefined list) and retrieve their weather.
    collection = collector.collect(arguments.cities or [])
    for failure in collection.failures:
        logger.warning("Skipped %s: %s", failure.city, failure.reason)
    if not collection.readings:
        logger.error("No city could be collected.")
        return 1

    # c. Process with pandas (°F, mph, ranking) and display.
    metric: Metric = arguments.sort_by
    report = rank_cities(
        build_report(collection.readings),
        metric,
        ascending=arguments.order == "asc",
        limit=arguments.limit,
    )
    print(report[list(CSV_HEADERS)].rename(columns=CSV_HEADERS).to_string(index=False))

    # d. Save the CSV under the exact name the exercise asks for, plus a chart of the metric.
    output_dir: Path = arguments.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / CSV_FILENAME
    csv_path.write_text(to_csv(report), encoding="utf-8")
    chart_path = output_dir / generate_file_name(
        "weather-chart", f"{metric}-ranked-{arguments.order}", "png"
    )
    chart_path.write_bytes(render_bar_chart(report, metric))
    logger.info("Saved %s and %s", csv_path, chart_path)
    return 0


def _parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="weather",
        description="Collect the current weather, rank it and save it as CSV and PNG.",
    )
    parser.add_argument(
        "--cities",
        nargs="+",
        metavar="CITY",
        help="city names, quoted when they have spaces (default: the 10 predefined cities)",
    )
    parser.add_argument(
        "--sort-by",
        type=Metric,
        choices=list(Metric),
        default=Metric.TEMPERATURE,
        help="metric to rank and chart by (default: %(default)s)",
    )
    parser.add_argument(
        "--order",
        choices=("desc", "asc"),
        default="desc",
        help="desc: highest first, asc: lowest first (default: %(default)s)",
    )
    parser.add_argument("--limit", type=_positive_int, metavar="N", help="keep the first N cities")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output"),
        help="where to save the files (default: %(default)s)",
    )
    return parser.parse_args(argv)


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number
