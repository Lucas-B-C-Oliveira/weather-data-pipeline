"""Runtime settings, read from environment variables or the API's `.env` file (via python-dotenv).

Every variable starts with `WEATHER_`; `.env.example` lists them. No secret has a default here: the
database URL, which holds a password, must be set in the environment or `apps/api/.env`. A variable
set in the environment wins over the file.
"""

from pathlib import Path

from connector_sdk.http import DEFAULT_CONNECT_TIMEOUT_SECONDS
from pydantic import AnyHttpUrl, Field, NonNegativeInt, PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from weather.errors import ConfigurationError

# `apps/api/.env`, next to `.env.example`, wherever the command runs from: a relative path would
# be read from the current directory, so `uv run weather` from the repository root would miss it
# (or read the root's Compose `.env`). Installed as a package (the Docker image), there is no such
# file, and only the environment counts.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # An empty variable counts as unset (Compose passes optional ones through as empty strings).
    model_config = SettingsConfigDict(
        env_prefix="WEATHER_", env_file=ENV_FILE, env_ignore_empty=True, extra="ignore"
    )

    database_url: SecretStr | None = Field(
        default=None,
        description="PostgreSQL connection string. Only the HTTP API and `weather-db` need it; the "
        "exercise's script does not. A secret: never logged, never shown in errors.",
    )
    request_timeout_seconds: PositiveFloat = Field(
        default=10,
        description="How long to wait for Open-Meteo's answer once connected.",
    )
    connect_timeout_seconds: PositiveFloat = Field(
        default=DEFAULT_CONNECT_TIMEOUT_SECONDS,
        description="How long to wait for a connection to Open-Meteo: a little over a multiple "
        "of 3 s, TCP's first retransmission, as requests advises (the connector SDK's default).",
    )
    max_retries: NonNegativeInt = 3
    collection_runs_per_minute: PositiveInt = Field(
        default=10,
        description="Collections (`POST /v1/collection-runs`) allowed per minute, across every "
        "caller.",
    )
    location_searches_per_minute: PositiveInt = Field(
        default=30,
        description="Place searches (`GET /v1/locations`) allowed per minute, across every caller: "
        "each one is one or two Open-Meteo calls.",
    )
    cors_origins: list[str] = Field(
        default=["*"],
        description="Browser origins allowed to call the API. Open by default: it has no auth.",
    )
    open_meteo_api_key: SecretStr | None = Field(
        default=None,
        description="An Open-Meteo commercial plan's key. Without one, the free API is used, for "
        "non-commercial use only (open-meteo.com/en/terms). A secret: never logged.",
    )
    open_meteo_forecast_url: AnyHttpUrl | None = Field(
        default=None,
        description="The forecast endpoint. Default: the free one, or the customer one "
        "(customer-api.open-meteo.com) with a key; another host for a self-hosted Open-Meteo.",
    )
    open_meteo_geocoding_url: AnyHttpUrl | None = Field(
        default=None,
        description="The geocoding endpoint. Default: the free one, or its `customer-` host with "
        'a key (open-meteo.com/en/docs/geocoding-api: "The server URL requires the prefix '
        'customer-.").',
    )
    open_meteo_deadline_seconds: PositiveFloat = Field(
        default=10,
        description="The most one call to Open-Meteo may take, retries and waits included: past "
        "it, the call fails, so a hung Open-Meteo never holds a collection longer.",
    )
    collection_time_limit_seconds: PositiveFloat = Field(
        default=10,
        description="The time a collection may spend calling Open-Meteo: past it, no new call "
        "starts, and the cities not reached fail saying so. With the per-call deadline and the "
        "database's, it bounds a collection; with the defaults (10 s each) that fits the server's "
        "shutdown window (see the API's Dockerfile).",
    )
    open_meteo_max_concurrent_requests: PositiveInt = Field(
        default=2,
        description="With a key: requests sent to Open-Meteo at once (2 is the API Standard "
        "plan, github.com/open-meteo/open-meteo, docs/api-rate-limiting.md). Without one, the "
        "free API takes one at a time.",
    )

    def require_database_url(self) -> str:
        """The database URL, or a clear error saying how to set it."""
        if self.database_url is None:
            raise ConfigurationError(
                "WEATHER_DATABASE_URL is not set. `pnpm start` sets it from .env; outside Docker, "
                "copy apps/api/.env.example to apps/api/.env and fill it in."
            )
        return self.database_url.get_secret_value()
