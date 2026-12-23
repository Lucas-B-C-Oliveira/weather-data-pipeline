"""The exercise's script: collect the current weather, display it and save it as CSV and PNG.

No database needed: it calls Open-Meteo and writes files.

    weather                                       # the 10 predefined cities, hottest first
    weather --cities Lisbon "New York" Nairobi    # any city, located by name
    weather --cities "Springfield, Illinois"      # one of several namesakes
    weather --sort-by humidity --order asc        # least humid first
"""

import argparse
import logging
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from file_naming import generate_file_name

from weather.attribution import DATA_CREDIT
from weather.collect.adapters.open_meteo import (
    OpenMeteoGeocoder,
    OpenMeteoWeatherProvider,
    open_meteo_client,
)
from weather.collect.cities import checked_city_name, city_names, normalize
from weather.collect.collector import WeatherCollector
from weather.config import Settings
from weather.export.charts import render_weather_chart
from weather.export.csv import CSV_FILENAME, to_csv, to_text_table
from weather.models import City, CityFailure, CityResolution
from weather.process.report import Metric, rank_cities

logger = logging.getLogger("weather")


def main(argv: list[str] | None = None) -> int:
    """Run the script and return the process exit code: 1 when no city could be collected."""
    arguments = _parse_arguments(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # The script reports outcomes, not HTTP calls: what failed becomes one line per reason below.
    # The SDK's line per call (the API logs it) and urllib3's line per retry would repeat it.
    logging.getLogger("connector_sdk").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.ERROR)

    settings = Settings()
    # Exercise steps a and b: the user's cities (or the predefined 10) and their weather. A city
    # that fails is reported and skipped, so one bad name never loses the others.
    with open_meteo_client(settings) as client:
        collector = WeatherCollector(OpenMeteoWeatherProvider(client), OpenMeteoGeocoder(client))
        collection = collector.collect(arguments.cities or [])
    # Which place each name became: a namesake is never picked silently.
    for resolution in collection.resolutions if arguments.cities else []:
        logger.info("%s", describe_resolution(resolution))
    for line in summarize_failures(collection.failures):
        logger.warning("%s", line)
    if not collection.readings:
        logger.error("No city could be collected.")
        return 1

    # Step c: pandas adds °F and mph and ranks the cities. Each is named as the API names it,
    # among the cities this run knows: the predefined ones and those it collected. "Paris, US"
    # alone is still "Paris (Texas, United States)": the name alone would be Paris, France.
    metric: Metric = arguments.sort_by
    rows = rank_cities(
        collection.readings,
        metric,
        name_of=city_names(reading.city for reading in collection.readings),
        ascending=arguments.order == "asc",
        limit=arguments.limit,
    )
    print(to_text_table(rows))

    # Step d: `weather_data.csv`, the name the exercise sets, plus the bonus chart.
    output_dir: Path = arguments.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / CSV_FILENAME
    # Bytes, not text: text mode would turn each "\n" into "\r\n" on Windows.
    csv_path.write_bytes(to_csv(rows).encode("utf-8"))
    chart_path = output_dir / generate_file_name(
        "weather-chart", f"{metric}-ranked-{arguments.order}", "png"
    )
    chart_path.write_bytes(render_weather_chart(rows, metric))
    logger.info("Saved %s and %s", csv_path, chart_path)
    # The CSV keeps the exercise's columns, so the credit its licence asks for is said here.
    logger.info("%s", DATA_CREDIT)
    return 0


def summarize_failures(failures: Sequence[CityFailure]) -> list[str]:
    """One line per reason: an outage that sinks every city is one line saying how many, not one
    identical line per city."""
    by_reason: dict[str, list[str]] = {}
    for failure in failures:
        by_reason.setdefault(failure.reason, []).append(failure.city)
    lines = []
    for reason, cities in by_reason.items():
        if len(cities) == 1:
            lines.append(f"Skipped {cities[0]}: {reason}")
        else:
            shown = ", ".join(city.split(",")[0] for city in cities[:3])
            more = f" and {len(cities) - 3} more" if len(cities) > 3 else ""  # noqa: PLR2004
            lines.append(f"Skipped {len(cities)} cities ({shown}{more}): {reason}")
    return lines


def describe_resolution(resolution: CityResolution) -> str:
    """`Springfield → Springfield, Missouri, United States. Also: Illinois, US; Ohio, US. Name one
    as "Springfield, Illinois".`, so a namesake is never picked silently.

    The hint names an alternative in another region: one in the same region ("Springfield,
    New Jersey" found Springfield Township, then Springfield) would be found by the same request.
    """
    city = resolution.city
    text = f"{resolution.query} → {city.label}"
    if not resolution.alternatives:
        return text
    others = "; ".join(_alternative(other, city) for other in resolution.alternatives)
    areas = Counter(_area(other) for other in resolution.alternatives)
    example = next(
        (
            other
            for other in resolution.alternatives
            if _area(other) and _area(other) != _area(city) and areas[_area(other)] == 1
        ),
        None,
    )
    if example is None:
        return f"{text}. Also: {others}."
    return f'{text}. Also: {others}. Name one as "{example.name}, {_area(example)}".'


def _area(city: City) -> str | None:
    """What a qualifier names: the region, or the country when the region is unknown."""
    return city.region or city.country_code


def _alternative(other: City, chosen: City) -> str:
    """`Illinois, US`, or `Springfield Downtown, New Jersey, US` when its name differs too."""
    name = other.name if normalize(other.name) != normalize(chosen.name) else None
    return (
        ", ".join(part for part in (name, other.region, other.country_code) if part) or other.label
    )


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
