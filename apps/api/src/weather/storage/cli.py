"""Database commands. In Docker, run them through pnpm: `pnpm db:<command>`.

weather-db migrate     apply every pending migration
weather-db rollback    undo the last migration
weather-db status      show the migration the database is at
weather-db seed        collect the exercise's 10 cities, so the API starts with data
weather-db reset       delete every row and table, then migrate again
"""

import argparse
import logging

from weather.collect.collector import WeatherCollector
from weather.collect.connectors.open_meteo import (
    OpenMeteoGeocoder,
    OpenMeteoWeatherProvider,
    create_http_client,
)
from weather.config import Settings
from weather.runs import execute_run
from weather.storage.migrate import downgrade_database, print_revision, upgrade_database
from weather.storage.repository import PostgresWeatherRepository, create_pool

logger = logging.getLogger("weather")


def main(argv: list[str] | None = None) -> int:
    command = _parse_arguments(argv).command
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    database_url = Settings().database_url

    match command:
        case "migrate":
            upgrade_database(database_url)
        case "rollback":
            downgrade_database(database_url, "-1")
        case "status":
            print_revision(database_url)
        case "reset":
            downgrade_database(database_url)
            upgrade_database(database_url)
            logger.info("Every table was dropped and recreated: the database is empty.")
        case "seed":
            return _seed(Settings())
    return 0


def _seed(settings: Settings) -> int:
    """Collect real, current weather for the exercise's cities: the seed is never made-up data."""
    http_client = create_http_client(settings.request_timeout_seconds, settings.max_retries)
    collector = WeatherCollector(
        OpenMeteoWeatherProvider(http_client), OpenMeteoGeocoder(http_client)
    )
    with create_pool(settings.database_url) as pool:
        run = execute_run(collector, PostgresWeatherRepository(pool))
    logger.info(
        "Seeded %d of %d cities (run %s).",
        run.readings_collected,
        len(run.requested_cities),
        run.id,
    )
    for failure in run.failures:
        logger.warning("Skipped %s: %s", failure.city, failure.reason)
    return 0 if run.readings_collected else 1


def _parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="weather-db", description="Manage the database.")
    parser.add_argument("command", choices=("migrate", "rollback", "status", "seed", "reset"))
    return parser.parse_args(argv)
