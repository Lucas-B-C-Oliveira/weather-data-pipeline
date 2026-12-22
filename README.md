# Weather Data Pipeline

Collects the current weather of any city from [Open-Meteo](https://open-meteo.com), processes it
with pandas and exports it as `weather_data.csv` and charts. A REST API serves it, a web app uses
the API.

## Run it

Needs [Docker](https://www.docker.com) (or [OrbStack](https://orbstack.dev)), Node 24+ and
[pnpm](https://pnpm.io) 10.

```bash
pnpm install
pnpm dev
```

`pnpm dev` builds the images, applies the database migrations and starts every service, each on a
free port. It prints where they are; usually:

| Service | URL |
|---|---|
| Web app | <http://localhost:3000> |
| API reference (Scalar) | <http://localhost:8000/docs> |
| OpenAPI document | <http://localhost:8000/openapi.json> |

| Command | What it does |
|---|---|
| `pnpm down` | Stops every service |
| `pnpm db:migrate` | Applies pending migrations (`pnpm dev` already does) |
| `pnpm --filter api dev` | Starts only the API and its database |
| `pnpm check` | Lint, type check and tests of every workspace |

Only the exercise's script, without Docker or a database ([uv](https://docs.astral.sh/uv/) needed):

```bash
cd apps/api && uv run weather
```

## Overview

```
                ┌──────────────────────── apps/api (Python) ────────────────────────┐
 Open-Meteo ───▶│ 1. collect ──▶ 2. process ──▶ 3. export ──▶ CSV, charts (PNG/SVG)  │
 (weather,      │   requests      pandas         matplotlib                         │
  geocoding)    │        └──▶ storage (PostgreSQL) ──▶ REST API (FastAPI) ──────────┼──▶ apps/web (Next.js)
                └───────────────────────────────────────────────────────────────────┘
```

| Workspace | What it is |
|---|---|
| [`apps/api`](apps/api) | The exercise's script, the pipeline and the REST API. Details in [its README](apps/api/README.md) |
| [`apps/web`](apps/web) | Ranks the cities, collects new ones and shows the charts. It only talks to the API |

## The exercise, item by item

All paths are under `apps/api/src/weather/`.

| Asked | Done | Where |
|---|---|---|
| Current temperature, wind speed and humidity from Open-Meteo | ✅ | `collect/connectors/open_meteo.py` |
| Use `requests` | ✅ | `collect/connectors/http.py` |
| At least 10 cities, from the attached list | ✅ The 10 attached cities, same coordinates | `collect/cities.py` |
| Bonus: lat/long from the city name with an external API | ✅ Open-Meteo geocoding, for any city not in the list | `collect/collector.py` |
| pandas DataFrame | ✅ | `process/report.py` |
| Temperature in °F, wind in mph | ✅ Calculated from °C and m/s | `process/report.py` |
| Filter or rank cities (highest temperature, lowest humidity…) | ✅ By temperature, humidity or wind, either order, top N | `process/report.py` |
| Export `weather_data.csv` | ✅ The example's exact columns | `export/csv.py` |
| `dotenv` | ✅ Settings read from `.env`; no key needed | `config.py` |
| Program: user input → retrieve → process and display → save CSV | ✅ `weather --cities Lisbon "New York"` | `cli.py` |
| Submit the CSV | ✅ From a real run | [`apps/api/output/weather_data.csv`](apps/api/output/weather_data.csv) |
| Comments and a README | ✅ | Code, this file, [apps/api](apps/api/README.md) |
| Bonus: chart with matplotlib | ✅ One bar per city, coloured by value | `export/charts.py`, [`output/temperature.png`](apps/api/output/temperature.png) |
| Bonus plus: charts over HTTP (FastAPI) | ✅ As an image (PNG) or a plot (SVG) | `GET /v1/weather/charts/{metric}.{png,svg}` |
| Bonus plus: CSV download over HTTP | ✅ | `GET /v1/weather.csv` |

## What makes the backend production-grade

| Concern | How | Where |
|---|---|---|
| Timeout, retries with backoff | Every call has a timeout; only 429 and 5xx are retried, with exponential backoff | `collect/connectors/http.py` |
| Rate limits | Honours `Retry-After`; every city is fetched in one request | `collect/connectors/` |
| Response validation | Fields, ranges and units are checked; a changed unit is rejected, not exported wrong | `collect/connectors/open_meteo.py` |
| One bad city never sinks the rest | Unknown names, invalid data and outages become `failures` on the run | `collect/collector.py` |
| Collect, process and export apart | One package per step, as the exercise orders them | `collect/`, `process/`, `export/` |
| New data sources are cheap | Adapters behind ports: another provider is one class | `collect/connectors/base.py` |
| No duplicate cities | A known name skips geocoding; a place within 25 km of a known city becomes it | `collect/cities.py` |
| Idempotent storage | One row per city and 15-minute observation: re-collecting updates it | `storage/repository.py` |
| Migrations | Alembic, versioned and reversible | `storage/migrations/` |
| Auditable runs | Every collection records what was asked, what came back and what failed | `POST /v1/runs`, `GET /v1/runs` |
| Consistent errors | RFC 9457 problem details, with every invalid field listed | `api/problems.py` |
| Easy to integrate | OpenAPI 3.1 with examples, Scalar reference, CORS, versioned paths (`/v1`), pagination | `api/` |
| Tested | 80+ tests, no network; database tests on a real PostgreSQL | `apps/api/tests/` |
| Shipped the same way everywhere | Docker images, CI running every check | `Dockerfile`s, `.github/workflows/ci.yml` |

## Using the API

Interactive reference: <http://localhost:8000/docs>. In **Postman** or **Insomnia**, import
<http://localhost:8000/openapi.json> to get every endpoint ready to call.

```bash
# Collect the 10 cities from the exercise (or name others: {"cities": ["Lisbon", "Tokyo"]})
curl -X POST localhost:8000/v1/runs

# The latest weather of each city, least humid first
curl 'localhost:8000/v1/weather?sort_by=humidity&order=asc'

# The same as the exercise's CSV, and as a chart
curl -O localhost:8000/v1/weather.csv
curl -o temperature.png localhost:8000/v1/weather/charts/temperature.png
```

| Method and path | What it does |
|---|---|
| `POST /v1/runs` | Collect the current weather of the named cities, or of the 10 predefined ones |
| `GET /v1/runs`, `GET /v1/runs/{id}` | Past collections: status, cities, failures and why |
| `GET /v1/weather` | Latest reading of each city, ranked (`sort_by`, `order`, `limit`, `city`) |
| `GET /v1/weather.csv` | The same ranking as `weather_data.csv` |
| `GET /v1/weather/charts/{metric}.{png,svg}` | Chart of `temperature`, `humidity` or `wind_speed` |
| `GET /v1/readings` | Every stored reading, newest first, paginated |
| `GET /v1/cities`, `GET /v1/locations?name=` | The predefined cities; any city's coordinates |
| `GET /health` | API and database readiness |
