# Weather API

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

Python service that collects the current weather from [Open-Meteo](https://open-meteo.com),
processes it with pandas, stores it in PostgreSQL and serves it over a documented REST API. It also
ships the exercise's script as a command-line tool.

How to run the script and use the API: the [root README](../../README.md#use-it).

- API reference (Scalar): <http://localhost:8000/docs>
- OpenAPI document: <http://localhost:8000/openapi.json>, also committed as [`openapi.json`](openapi.json)
- Errors are [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problems (`application/problem+json`).

## How it is built

```
src/weather/
├── collect/            1. Collect: city names → coordinates → current weather
│   ├── ports.py           what the collector needs: WeatherProvider, Geocoder
│   ├── adapters/          ports implemented over connectors (packages/connector-*)
│   │   └── open_meteo.py    Open-Meteo answers → City, WeatherReading
│   ├── quality.py         what makes a reading suspect
│   ├── cities.py          the exercise's 10 cities; known-city lookup by name or distance
│   └── collector.py       resolves cities and collects them; every problem becomes a failure
├── process/report.py   2. Process: °F, mph, ranking (pandas stays inside; callers get ReportRow)
├── export/             3. Export: csv.py (weather_data.csv), charts.py (what each chart shows;
│                         packages/charts draws it)
├── storage/            PostgreSQL: repository.py (raw SQL), migrations/ (Alembic), cli.py (weather-db)
├── runs.py             a collection, stored with its audit record
├── api/                FastAPI: routes, schemas, RFC 9457 errors, OpenAPI
└── cli.py              the exercise's script
```

The script runs collect → process → export. The API adds storage in between, so it can serve the
latest reading of every city ever collected.

## Development

```bash
uv sync
uv run pytest                     # database tests run when TEST_DATABASE_URL is set
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run weather-db migrate         # also: rollback, status, seed, reset (WEATHER_DATABASE_URL)
uv run alembic revision -m "..."  # new migration in src/weather/storage/migrations/versions
pnpm openapi                      # regenerate openapi.json after changing the API
```

Tests never touch the network. Settings (`WEATHER_DATABASE_URL`, `WEATHER_REQUEST_TIMEOUT_SECONDS`,
`WEATHER_MAX_RETRIES`, `WEATHER_CORS_ORIGINS`) come from the environment or a `.env` file.
