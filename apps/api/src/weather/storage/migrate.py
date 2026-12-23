"""The database migrations from code, as `alembic` does from the shell."""

from pathlib import Path

from alembic import command
from alembic.config import Config

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def upgrade_database(database_url: str, revision: str = "head") -> None:
    command.upgrade(_config(database_url), revision)


def downgrade_database(database_url: str, revision: str = "base") -> None:
    command.downgrade(_config(database_url), revision)


def print_revision(database_url: str) -> None:
    """Print the revision the database is at, marked `(head)` when it is up to date."""
    command.current(_config(database_url))


def _config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    # Not `set_main_option("sqlalchemy.url", ...)`: that value goes through configparser, where a
    # `%` (common in an encoded password) is interpolation syntax and breaks (alembic.sqlalchemy.
    # org/en/latest/api/config.html#alembic.config.Config.set_main_option). `env.py` reads this.
    config.attributes["database_url"] = database_url
    return config
