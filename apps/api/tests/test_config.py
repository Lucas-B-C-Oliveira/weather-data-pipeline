import pytest

from weather.config import Settings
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
