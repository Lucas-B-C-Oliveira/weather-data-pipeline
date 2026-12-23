"""Database commands. In Docker, run them through pnpm: `pnpm db:<command>`.

weather-db setup       migrate, then seed while there is no data (Compose runs it at start)
weather-db migrate     apply every pending migration
weather-db rollback    undo the last migration
weather-db status      show the migration the database is at
weather-db seed        collect the exercise's 10 cities, so the API starts with data
weather-db reset       delete every row and table, then migrate again
"""

import argparse
import logging

from weather.collect.adapters.open_meteo import (
    OpenMeteoGeocoder,
    OpenMeteoWeatherProvider,
    open_meteo_client,
)
from weather.collect.collector import WeatherCollector
from weather.config import Settings
from weather.errors import WeatherError
from weather.runs import execute_run
from weather.storage.migrate import downgrade_database, print_revision, upgrade_database
from weather.storage.repository import PostgresWeatherRepository, open_pool

logger = logging.getLogger("weather")


def main(argv: list[str] | None = None) -> int:
    command = _parse_arguments(argv).command
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        return _run(command, Settings())
    except WeatherError as error:
        # An expected failure (no URL, database unreachable): one line, not a traceback.
        logger.error("%s", error)
        return 1


def _run(command: str, settings: Settings) -> int:
    match command:
        case "setup":
            return _setup(settings)
        case "migrate":
            upgrade_database(settings.require_database_url())
        case "rollback":
            downgrade_database(settings.require_database_url(), "-1")
        case "status":
            print_revision(settings.require_database_url())
        case "reset":
            downgrade_database(settings.require_database_url())
            upgrade_database(settings.require_database_url())
            logger.info("Every table was dropped and recreated: the database is empty.")
        case "seed":
            return _seed(settings)
    return 0


def _setup(settings: Settings) -> int:
    """Bring the database up to date. Running it again changes nothing that is already done.

    Migrations already applied are skipped. The seed runs only while no collection exists, and its
    failure (Open-Meteo unreachable) does not stop the API from starting.
    """
    upgrade_database(settings.require_database_url())
    with open_pool(settings.require_database_url()) as pool:
        has_data = PostgresWeatherRepository(pool).list_runs(limit=1, offset=0).total > 0
    if has_data:
        logger.info("The database already has data: no seed needed.")
        return 0
    if _seed(settings) != 0:
        logger.warning("Seeding failed; the API starts empty. Retry with `pnpm db:seed`.")
    return 0


def _seed(settings: Settings) -> int:
    """Collect real, current weather for the exercise's cities: the seed is never made-up data."""
    with (
        open_meteo_client(settings) as client,
        open_pool(settings.require_database_url()) as pool,
    ):
        collector = WeatherCollector(OpenMeteoWeatherProvider(client), OpenMeteoGeocoder(client))
        run = execute_run(collector, PostgresWeatherRepository(pool)).run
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
    parser.add_argument(
        "command", choices=("setup", "migrate", "rollback", "status", "seed", "reset")
    )
    return parser.parse_args(argv)
