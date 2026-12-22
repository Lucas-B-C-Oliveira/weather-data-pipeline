"""Runtime settings, read from environment variables or a local `.env` file (via python-dotenv)."""

from pydantic import Field, NonNegativeInt, PositiveFloat, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="WEATHER_", env_file=".env", extra="ignore")

    database_url: str = Field(
        default="postgresql://weather:weather@localhost:5432/weather",
        description="PostgreSQL connection string. Only the HTTP API needs it; the CLI does not.",
    )
    request_timeout_seconds: PositiveFloat = 10
    max_retries: NonNegativeInt = 3
    runs_per_minute: PositiveInt = Field(
        default=10,
        description="Collections (`POST /v1/runs`) allowed per minute, across every caller.",
    )
    cors_origins: list[str] = Field(
        default=["*"],
        description="Browser origins allowed to call the API. Open by default: it has no auth.",
    )
