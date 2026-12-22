"""Runtime settings, read from environment variables or a local `.env` file."""

from pathlib import Path

from pydantic import NonNegativeInt, PositiveFloat
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="WEATHER_", env_file=".env", extra="ignore")

    request_timeout_seconds: PositiveFloat = 10
    max_retries: NonNegativeInt = 3
    output_dir: Path = Path("output")
    database_path: Path = Path("weather_history.db")
