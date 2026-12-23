import re
import tomllib
import warnings
from pathlib import Path

import pytest
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory

from weather.api.app import UVICORN_GRACEFUL_SECONDS, run_budget_seconds, run_drain_seconds
from weather.config import ENV_FILE, Settings
from weather.errors import ConfigurationError
from weather.storage.migrate import MIGRATIONS_DIR

MIGRATIONS_ENV = MIGRATIONS_DIR / "env.py"


def test_the_database_url_has_no_default_and_says_how_to_set_it(monkeypatch):
    monkeypatch.delenv("WEATHER_DATABASE_URL", raising=False)
    settings = Settings(_env_file=None)

    with pytest.raises(ConfigurationError, match="WEATHER_DATABASE_URL is not set"):
        settings.require_database_url()


def test_the_database_url_is_a_secret_never_shown():
    settings = Settings(_env_file=None, database_url="postgresql://weather:hunter2@db/weather")

    assert "hunter2" not in repr(settings)
    assert "hunter2" not in str(settings.model_dump())
    assert settings.require_database_url() == "postgresql://weather:hunter2@db/weather"


def test_reads_the_api_s_env_file_whatever_the_current_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("WEATHER_MAX_RETRIES", raising=False)
    (tmp_path / ".env").write_text("WEATHER_MAX_RETRIES=7\n")
    monkeypatch.chdir(tmp_path)

    assert Path(__file__).resolve().parents[1] / ".env" == ENV_FILE
    assert Settings().max_retries != 7  # another directory's .env is not this API's


def test_an_empty_variable_counts_as_unset(monkeypatch):
    # Docker Compose passes an optional variable through as an empty string.
    monkeypatch.setenv("WEATHER_OPEN_METEO_API_KEY", "")
    monkeypatch.setenv("WEATHER_OPEN_METEO_FORECAST_URL", "")

    settings = Settings(_env_file=None)

    assert settings.open_meteo_api_key is None
    assert settings.open_meteo_forecast_url is None


def test_the_alembic_file_uses_current_options_and_its_logging(tmp_path):
    """No legacy path splitting (Alembic warns about it), and logging sections env.py reads."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        config = AlembicConfig(Path(__file__).resolve().parents[1] / "alembic.ini")
        ScriptDirectory.from_config(config)

    assert config.get_main_option("path_separator") == "os"
    assert "fileConfig(context.config.config_file_name)" in MIGRATIONS_ENV.read_text()


def test_production_builds_psycopg_s_c_implementation_and_development_uses_the_binary():
    """psycopg's docs prefer a local build for production. The runtime image's build fails
    unless psycopg loads its C implementation (the `RUN ... __impl__ == 'c'` step)."""
    api = Path(__file__).resolve().parents[1]
    groups = tomllib.loads((api / "pyproject.toml").read_text())["dependency-groups"]
    dockerfile = (api / "Dockerfile").read_text()

    assert "psycopg[c]==3.3.10" in groups["production"]
    assert "psycopg[binary]==3.3.10" in groups["dev"]
    assert "uv sync --locked --no-dev --group production --no-editable" in dockerfile
    assert "psycopg.pq.__impl__ == 'c'" in dockerfile


def test_the_shutdown_window_covers_the_longest_collection():
    """uvicorn's graceful wait plus the lifespan's wait for runs still inside must cover the
    longest a collection can take, and Compose must not kill the API before both end."""
    api = Path(__file__).resolve().parents[1]
    dockerfile = (api / "Dockerfile").read_text()
    compose = (api.parents[1] / "docker-compose.prod.yml").read_text()
    graceful = int(re.search(r'"--timeout-graceful-shutdown", "(\d+)"', dockerfile)[1])
    stop_grace = int(re.search(r"stop_grace_period: (\d+)s", compose)[1])
    settings = Settings(_env_file=None)

    assert graceful == UVICORN_GRACEFUL_SECONDS
    assert run_budget_seconds(settings) == 55
    assert graceful + run_drain_seconds(settings) >= run_budget_seconds(settings)
    assert stop_grace > graceful + run_drain_seconds(settings)


def test_every_test_has_a_time_limit(pytestconfig):
    """A regression that hangs fails the run instead of stalling CI forever."""
    assert float(pytestconfig.getini("timeout")) > 0
    assert pytestconfig.getini("timeout_method") == "thread"
