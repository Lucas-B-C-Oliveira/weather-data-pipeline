"""The exercise's script: collect the current weather, display it and save it as CSV and PNG.

No database needed: it calls Open-Meteo and writes files. `main` runs four steps, in order:

1. Input: which cities, from the command line (`--cities`; by default the exercise's 10), and
   how to rank them. Settings (timeouts, retries) come from the environment or `apps/api/.env`,
   read by python-dotenv (`config.py`).
2. Retrieve: a name that is not predefined is located with Open-Meteo's geocoding API (the
   bonus); then the current weather of every city comes from Open-Meteo's forecast API, in one
   HTTP request made with `requests` (through the connector SDK, `packages/connector-sdk`).
3. Process and display: pandas builds a DataFrame, converts °C to °F and m/s to mph, ranks the
   cities by one metric (`--sort-by`, `--order`) and keeps the first N (`--limit`). The table is
   printed: coloured in a terminal, plain text when redirected (`terminal.py`).
4. Save: `weather_data.csv`, the exercise's file, and a bar chart drawn with matplotlib.

    weather                                       # the 10 predefined cities, hottest first
    weather --cities Lisbon "New York" Nairobi    # any city, located by name
    weather --cities "Springfield, Illinois"      # one of several namesakes
    weather --sort-by humidity --order asc        # least humid first
"""

import argparse
import logging
import os
from pathlib import Path

from file_naming import generate_file_name
from pydantic import ValidationError

from weather.attribution import DATA_CREDIT
from weather.collect.adapters.open_meteo import (
    OpenMeteoGeocoder,
    OpenMeteoWeatherProvider,
    open_meteo_client,
)
from weather.collect.cities import checked_city_name, city_names
from weather.collect.collector import WeatherCollector
from weather.config import Settings
from weather.export.charts import render_weather_chart
from weather.export.csv import CSV_FILENAME, to_csv
from weather.models import Collection
from weather.process.report import Metric, ReportRow, rank_cities
from weather.script_messages import describe_resolution, summarize_failures
from weather.terminal import configure_logging, show_ranking

logger = logging.getLogger("weather")


def main(argv: list[str] | None = None) -> int:
    """Run the script and return the process exit code: 1 when a setting or the output folder is
    unusable (said in one line, before Open-Meteo is called), or when no city could be collected.
    """
    arguments = read_input(argv)  # 1. Input
    settings = read_settings()
    if settings is None or not prepare_output_dir(arguments.output_dir):
        return 1
    collection = retrieve(arguments.cities or [], settings)  # 2. Retrieve
    if not collection.readings:
        logger.error("No city could be collected.")
        return 1
    rows = process(collection, arguments)  # 3. Process...
    show_ranking(rows, arguments.sort_by, arguments.order)  # ...and display
    save(rows, arguments)  # 4. Save
    return 0


def read_input(argv: list[str] | None) -> argparse.Namespace:
    """Step 1: the cities and the ranking the user asked for, and the script's logging."""
    arguments = _parse_arguments(argv)
    configure_logging()  # coloured in a terminal, plain `LEVEL message` elsewhere
    # The script reports outcomes, not HTTP calls: what failed becomes one line per reason. The
    # SDK's line per call and the collector's line per failure (both for the API's log), and
    # urllib3's line per retry, would repeat it.
    logging.getLogger("connector_sdk").setLevel(logging.WARNING)
    logging.getLogger("weather.collect").setLevel(logging.ERROR)
    logging.getLogger("urllib3").setLevel(logging.ERROR)
    return arguments


def read_settings() -> Settings | None:
    """Step 1 too: the settings from the environment or `apps/api/.env`, or None after one line
    naming each invalid variable. The value is not repeated: it may be a secret."""
    try:
        return Settings()
    except ValidationError as error:
        problems = "; ".join(
            f"WEATHER_{'_'.join(str(part) for part in e['loc']).upper()}: {e['msg']}"
            for e in error.errors()
        )
        logger.error("Invalid setting: %s", problems)
        return None


def prepare_output_dir(output_dir: Path) -> bool:
    """Step 1 too: the folder the files go to, created if missing and writable, or False after
    one line saying why. Checked before any call, so a typo never costs a collection."""
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        logger.error("Cannot use --output-dir %s: %s", output_dir, error.strerror or error)
        return False
    if not os.access(output_dir, os.W_OK | os.X_OK):
        logger.error("Cannot use --output-dir %s: it is not writable", output_dir)
        return False
    return True


def retrieve(city_names_asked: list[str], settings: Settings) -> Collection:
    """Step 2: each name located (geocoding, unless predefined), then every city's weather.

    A city that fails is reported and skipped, so one bad name never loses the others.
    """
    with open_meteo_client(settings) as client:
        collector = WeatherCollector(OpenMeteoWeatherProvider(client), OpenMeteoGeocoder(client))
        collection = collector.collect(city_names_asked)
    # Which place each name became: a namesake ("Springfield") is never picked silently.
    for resolution in collection.resolutions if city_names_asked else []:
        logger.info("%s", describe_resolution(resolution))
    for line in summarize_failures(collection.failures):
        logger.warning("%s", line)
    return collection


def process(collection: Collection, arguments: argparse.Namespace) -> list[ReportRow]:
    """Step 3: pandas adds °F and mph, ranks the cities by the metric asked for, keeps the top.

    Each city is named as the API names it, among the cities this run knows (the predefined ones
    and those it collected): "Paris, US" alone is still "Paris (Texas, United States)".
    """
    return rank_cities(
        collection.readings,
        arguments.sort_by,
        name_of=city_names(reading.city for reading in collection.readings),
        ascending=arguments.order == "asc",
        limit=arguments.limit,
    )


def save(rows: list[ReportRow], arguments: argparse.Namespace) -> None:
    """Step 4: `weather_data.csv` (the name the exercise sets) and the bonus bar chart."""
    metric: Metric = arguments.sort_by
    output_dir: Path = arguments.output_dir  # created and checked by `prepare_output_dir`
    csv_path = output_dir / CSV_FILENAME
    # Bytes, not text: text mode would turn each "\n" into "\r\n" on Windows. Every name was
    # checked for characters UTF-8 cannot hold; "replace" keeps a missed one from losing the file.
    csv_path.write_bytes(to_csv(rows).encode("utf-8", errors="replace"))
    chart_path = output_dir / generate_file_name(
        "weather-chart", f"{metric}-ranked-{arguments.order}", "png"
    )
    chart_path.write_bytes(render_weather_chart(rows, metric))
    logger.info("Saved %s and %s", csv_path, chart_path)
    # The CSV keeps the exercise's columns, so the credit its licence asks for is said here.
    logger.info("%s", DATA_CREDIT)


def _parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="weather",
        description="Collect the current weather, rank it and save it as CSV and PNG.",
    )
    parser.add_argument(
        "--cities",
        nargs="+",
        type=_city_name,
        metavar="CITY",
        help="city names, quoted when they have spaces; narrow one down with its region or "
        'country: "Springfield, Illinois" (default: the 10 predefined cities)',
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


def _city_name(value: str) -> str:
    try:
        return checked_city_name(value.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number
