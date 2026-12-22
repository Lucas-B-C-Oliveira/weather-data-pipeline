# Weather API

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

Python service that collects the current weather from [Open-Meteo](https://open-meteo.com),
processes it with pandas, stores it in PostgreSQL and serves it over a documented REST API. It also
ships the exercise's script as a command-line tool.

## The script (`weather`)

Needs only Python and [uv](https://docs.astral.sh/uv/); no database, no API key.

```bash
uv run weather                                     # the 10 cities from the exercise, hottest first
uv run weather --cities Lisbon "New York" Nairobi  # any city, located by name
uv run weather --sort-by humidity --order asc      # least humid first
uv run weather --sort-by wind_speed --limit 5      # the 5 windiest
```

It prints the table and writes, in `output/`:

| File | Content |
|---|---|
| `weather_data.csv` | One row per city, in ranking order |
| `weather-chart_<date>_<time>_<metric>-ranked-<order>_<id>.png` | Bar chart of the metric the cities were ranked by |

The committed [`output/weather_data.csv`](output/weather_data.csv) and
[`output/weather-chart_2026-12-22_15-31-50_temperature-ranked-desc_kiambo.png`](output/weather-chart_2026-12-22_15-31-50_temperature-ranked-desc_kiambo.png) come from a real run.

### Reading the CSV

| Column | Meaning |
|---|---|
| `City` | City name |
| `Temperature (C)` | Air temperature 2 m above ground, from Open-Meteo |
| `Temperature (F)` | `°C × 9/5 + 32`, calculated with pandas |
| `Humidity (%)` | Relative humidity 2 m above ground |
| `Wind Speed (m/s)` | Wind speed 10 m above ground, requested in m/s from Open-Meteo |
| `Wind Speed (mph)` | `m/s × 2.236936`, calculated with pandas |

## The REST API

`pnpm start` at the repository root starts it with its database, migrated and seeded. Then:

- API reference (Scalar): <http://localhost:8000/docs>
- OpenAPI document: <http://localhost:8000/openapi.json>, also committed as [`openapi.json`](openapi.json)

| Endpoint | Returns | Main parameters |
|---|---|---|
| `POST /v1/collection-runs` | The new collection run (`201`, with `Location`): status, cities collected, failures and why | Body `{"cities": ["Lisbon"]}`; no body collects the exercise's 10 |
| `GET /v1/collection-runs` | Past collection runs, newest first, paginated | `limit`, `offset` |
| `GET /v1/collection-runs/{id}` | One collection run | `id` |
| `GET /v1/weather` | The latest reading of each city, ranked, with °F and mph | `sort_by`, `order`, `limit`, `city` |
| `GET /v1/weather.csv` | The same ranking, as the exercise's CSV | As above, plus `temperature_unit`, `wind_speed_unit` |
| `GET /v1/weather/charts/{metric}.{png,svg}` | A bar chart of `temperature`, `humidity` or `wind_speed` | `order`, `limit`, `city`, `theme`, `temperature_unit`, `wind_speed_unit` |
| `GET /v1/readings` | Every stored reading, newest first, paginated | `city`, `limit`, `offset` |
| `GET /v1/cities` | Every known city, with coordinates; `predefined` marks the exercise's 10 | None |
| `GET /v1/predefined-cities` | The exercise's 10 cities, with coordinates | None |
| `GET /v1/locations` | Places matching a name, with coordinates (Open-Meteo geocoding) | `name`, `limit` |
| `GET /health` | Whether the API and its database are up | None |

```bash
curl -X POST localhost:8000/v1/collection-runs -H 'Content-Type: application/json' -d '{"cities": ["Lisbon", "Tokyo"]}'
curl 'localhost:8000/v1/weather?sort_by=humidity&order=asc&limit=3'
curl -O localhost:8000/v1/weather.csv
```

Errors are [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problems (`application/problem+json`).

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
