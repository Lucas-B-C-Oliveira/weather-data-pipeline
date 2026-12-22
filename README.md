# Weather Data Pipeline

Collects the current weather of any city from [Open-Meteo](https://open-meteo.com), processes it
with pandas, stores it in PostgreSQL, and serves it through a documented REST API and a web app.

| Workspace | What it is |
|---|---|
| [`apps/api`](apps/api) | Python: the exercise's script, the data pipeline and the REST API (FastAPI) |
| [`apps/web`](apps/web) | Next.js: ranks the cities and collects new ones through Server Actions |

## Run it

Needs Docker, Node 24+ and pnpm.

```bash
pnpm install
pnpm dev
```

`pnpm dev` prints where each service is. It uses ports 3000 (web), 8000 (API) and 5432
(PostgreSQL) when they are free, and the next free port otherwise, so it never clashes with other
services on your machine. To force a port: `WEB_PORT=4000 pnpm dev`.

`pnpm dev` starts every service in Docker with Compose and hot reload. To start one service and
what it depends on: `pnpm --filter api dev` or `pnpm --filter web dev`. Stop with `pnpm down`.

To run only the exercise's script, without Docker: `cd apps/api && uv run weather`
(see [apps/api](apps/api/README.md)).

## The exercise, item by item

| Asked | Where |
|---|---|
| Current temperature, wind speed and humidity from Open-Meteo, with `requests` | [`connectors/open_meteo.py`](apps/api/src/weather/connectors/open_meteo.py), [`connectors/http.py`](apps/api/src/weather/connectors/http.py) |
| At least 10 cities, from the attached list | [`cities.py`](apps/api/src/weather/cities.py) |
| Bonus: latitude and longitude from the city name | Open-Meteo geocoding, used for any city not in the list |
| pandas DataFrame, °F and mph, ranking | [`report.py`](apps/api/src/weather/report.py) |
| User input for cities | `--cities` in the script, the body of `POST /v1/runs`, the form in the web app |
| Display, then save `weather_data.csv` | [`cli.py`](apps/api/src/weather/cli.py); output committed in [`apps/api/output`](apps/api/output) |
| `dotenv` for settings | `pydantic-settings` reads `.env` through python-dotenv; no key is needed |
| Bonus: chart with matplotlib | [`charts.py`](apps/api/src/weather/charts.py) |
| Bonus plus: graphs and CSV over HTTP | `GET /v1/weather/charts/{metric}.png`, `GET /v1/weather.csv` |

## Checks

```bash
pnpm check    # lint, type check and tests of every workspace, through Turborepo
pnpm build
```

CI runs the same, with PostgreSQL for the database tests, and builds both production images.
