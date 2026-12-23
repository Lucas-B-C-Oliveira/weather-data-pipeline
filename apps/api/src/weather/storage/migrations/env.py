"""Alembic environment: applies the migrations in `versions/` to WEATHER_DATABASE_URL.

`weather.storage.migrate` passes the URL in `config.attributes`, Alembic's dictionary "to pass
objects into an env.py script" (alembic.sqlalchemy.org/en/latest/api/config.html), not as an
ini option: options go through configparser, which reads a `%` in a password as interpolation.
Run from the shell (`alembic upgrade head`), the URL comes from WEATHER_DATABASE_URL.
"""

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from weather.config import Settings

DATABASE_URL = "database_url"


def sqlalchemy_url(database_url: str) -> str:
    """The same database, through the psycopg 3 driver the API already uses."""
    return database_url.replace("postgresql://", "postgresql+psycopg://", 1)


def run_migrations() -> None:
    url = context.config.attributes.get(DATABASE_URL) or Settings().require_database_url()
    # One connection, closed when the migrations end: no pool to keep, as in the env.py of
    # Alembic's own templates (`poolclass=pool.NullPool`).
    engine = create_engine(sqlalchemy_url(url), poolclass=NullPool)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, transaction_per_migration=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
