from pathlib import Path

import pytest

from weather.config import ENV_FILE, Settings
from weather.errors import ConfigurationError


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
