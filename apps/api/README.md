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
│   ├── cities.py          the exercise's 10 cities; "Name, qualifier" queries; known cities by id
│   └── collector.py       resolves names to places and collects them; problems become failures
├── process/            2. Process
│   ├── report.py          °F, mph, ranking (pandas stays inside; callers get ReportRow)
│   └── freshness.py       how old a reading is, judged when it is read
├── export/             3. Export: csv.py (weather_data.csv), charts.py (what each chart shows;
│                         packages/charts draws it)
├── storage/            PostgreSQL: repository.py (raw SQL), migrations/ (Alembic), cli.py (weather-db)
├── runs.py             a collection, stored with its audit record
├── models.py           the domain: City, WeatherReading, CollectionRun...
├── config.py           settings from WEATHER_* variables
├── errors.py           the project's expected failures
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
(cd ../.. && pnpm openapi)         # regenerate openapi.json and the web app's types; CI checks both
```

Tests never touch the network. Settings (`WEATHER_DATABASE_URL`, `WEATHER_REQUEST_TIMEOUT_SECONDS`,
`WEATHER_MAX_RETRIES`, `WEATHER_COLLECTION_RUNS_PER_MINUTE`, `WEATHER_LOCATION_SEARCHES_PER_MINUTE`,
`WEATHER_CORS_ORIGINS`) come from the environment or a `.env` file; `.env.example` lists them.
