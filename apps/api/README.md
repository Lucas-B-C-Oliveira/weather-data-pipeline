# Weather API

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
| `<metric>.png` | Bar chart of the metric the cities were ranked by |

The committed [`output/weather_data.csv`](output/weather_data.csv) and
[`output/temperature.png`](output/temperature.png) come from a real run.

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

`pnpm dev` at the repository root starts it with its database. Then:

- Swagger UI: <http://localhost:8000/docs>
- ReDoc: <http://localhost:8000/redoc>
- OpenAPI document: <http://localhost:8000/openapi.json>, also committed as [`openapi.json`](openapi.json)

| Method and path | What it does |
|---|---|
| `POST /v1/runs` | Collect the current weather of the named cities, or of the 10 predefined ones |
| `GET /v1/runs` | Past collections, newest first, paginated |
| `GET /v1/runs/{id}` | One collection: status, counts and every failed city with its reason |
| `GET /v1/weather` | Latest reading of each city, ranked by `sort_by` and `order`, optionally `limit`ed |
| `GET /v1/weather.csv` | The same ranking as `weather_data.csv` |
| `GET /v1/weather/charts/{metric}.png` | Bar chart of `temperature`, `humidity` or `wind_speed` |
| `GET /v1/readings` | Every stored reading, newest first, paginated, filterable by `city` |
| `GET /v1/cities` | The 10 predefined cities |
| `GET /v1/locations?name=` | Coordinates of any city, from Open-Meteo geocoding |
| `GET /health` | API and database readiness |

```bash
curl -X POST localhost:8000/v1/runs -H 'Content-Type: application/json' -d '{"cities": ["Lisbon", "Tokyo"]}'
curl 'localhost:8000/v1/weather?sort_by=humidity&order=asc&limit=3'
curl -O localhost:8000/v1/weather.csv
```

Errors are [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problems (`application/problem+json`).

## How it is built

```
src/weather/
├── connectors/      Adapters to external APIs
│   ├── base.py        the ports: WeatherProvider, Geocoder
│   ├── http.py        shared HTTP client: timeout, retries with backoff, error translation
│   └── open_meteo.py  Open-Meteo adapters and the contract their responses must meet
├── collector.py     city names → coordinates → readings, every problem reported per city
├── report.py        pandas: °F, mph, ranking, CSV
├── charts.py        matplotlib charts
├── repository.py    PostgreSQL storage (schema in schema.sql)
├── runs.py          one collection, persisted with its audit record
├── api/             FastAPI: routes, schemas, problem details
└── cli.py           the exercise's script
```

- **Adapters behind ports.** The collector depends on `WeatherProvider` and `Geocoder`, not on
  Open-Meteo. Another provider is one new class; nothing else changes.
- **One request for every city.** Open-Meteo accepts many coordinates per call, which spares its
  rate limit.
- **Retries only what can recover.** 429 and 5xx are retried with exponential backoff, honouring
  `Retry-After`. Other errors fail at once, with the API's own message.
- **Responses are validated, units included.** If Open-Meteo changes a field, a value or a unit,
  that city is reported as failed instead of exported wrong.
- **One bad city never sinks a run.** Unknown names, invalid data and outages become `failures` on
  the run, so its status says `succeeded`, `partial` or `failed`.
- **Idempotent storage.** Readings are keyed by city and observation time: collecting twice in the
  same 15-minute window updates instead of duplicating.

## Development

```bash
uv sync
uv run pytest            # database tests run when TEST_DATABASE_URL is set
uv run ruff check . && uv run ruff format --check .
uv run mypy
pnpm openapi             # regenerate openapi.json after changing the API
```

Tests never touch the network. Settings (`WEATHER_DATABASE_URL`, `WEATHER_REQUEST_TIMEOUT_SECONDS`,
`WEATHER_MAX_RETRIES`) are read from the environment or a `.env` file.
