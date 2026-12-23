"""Runtime settings, read from environment variables or the API's `.env` file (via python-dotenv).

Every variable starts with `WEATHER_`; `.env.example` lists them. No secret has a default here:
the database URL, which holds a password, must come from the environment. A variable set in the
environment wins over the file.
"""

from pathlib import Path

from pydantic import Field, NonNegativeInt, PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from weather.errors import ConfigurationError

# `apps/api/.env`, next to `.env.example`, wherever the command runs from: a relative path would
# be read from the current directory, so `uv run weather` from the repository root would miss it
# (or read the root's Compose `.env`). Installed as a package (the Docker image), there is no such
# file, and only the environment counts.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="WEATHER_", env_file=ENV_FILE, extra="ignore")

    database_url: SecretStr | None = Field(
        default=None,
        description="PostgreSQL connection string. Only the HTTP API and `weather-db` need it; the "
        "exercise's script does not. A secret: never logged, never shown in errors.",
    )
    request_timeout_seconds: PositiveFloat = 10
    max_retries: NonNegativeInt = 3
    collection_runs_per_minute: PositiveInt = Field(
        default=10,
        description="Collections (`POST /v1/collection-runs`) allowed per minute, across every "
        "caller.",
    )
    location_searches_per_minute: PositiveInt = Field(
        default=30,
        description="Place searches (`GET /v1/locations`) allowed per minute, across every caller: "
        "each one is an Open-Meteo call.",
    )
    cors_origins: list[str] = Field(
        default=["*"],
        description="Browser origins allowed to call the API. Open by default: it has no auth.",
    )

    def require_database_url(self) -> str:
        """The database URL, or a clear error saying how to set it."""
        if self.database_url is None:
            raise ConfigurationError(
                "WEATHER_DATABASE_URL is not set. `pnpm start` sets it from .env; outside Docker, "
                "copy apps/api/.env.example to apps/api/.env and fill it in."
            )
        return self.database_url.get_secret_value()
