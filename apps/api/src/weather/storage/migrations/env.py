"""Alembic environment: applies the migrations in `versions/` to WEATHER_DATABASE_URL."""

from alembic import context
from sqlalchemy import create_engine

from weather.config import Settings


def sqlalchemy_url(database_url: str) -> str:
    """The same database, through the psycopg 3 driver the API already uses."""
    return database_url.replace("postgresql://", "postgresql+psycopg://", 1)


def run_migrations() -> None:
    url = context.config.get_main_option("sqlalchemy.url") or Settings().require_database_url()
    engine = create_engine(sqlalchemy_url(url))
    with engine.connect() as connection:
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
