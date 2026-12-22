# Weather Data Pipeline

Collects the current weather for a list of cities from the [Open-Meteo API](https://open-meteo.com),
processes it with pandas and exports it to `output/weather_data.csv`.

## Quick start

Requires Python 3.11+. No API key is needed.

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

weather-pipeline
```

## Usage

```bash
weather-pipeline                                      # 12 predefined cities, hottest first
weather-pipeline --cities Lisbon "New York" Nairobi   # any city, found by name
weather-pipeline --rank-by humidity --ascending       # least humid first
weather-pipeline --rank-by wind --top 5               # the 5 windiest
```

Each run prints the table and writes:

| File | Content |
|---|---|
| `output/weather_data.csv` | The processed data, already ranked |
| `output/<metric>.png` | Bar chart of the metric used to rank |
| `weather_history.db` | SQLite history of every reading, used by the HTTP API |

Settings such as timeout and retries can be changed in a `.env` file; see `.env.example`.

### Reading the CSV

One row per city, in ranking order.

| Column | Meaning |
|---|---|
| `City` | City name |
| `Temperature (C)`, `Temperature (F)` | Air temperature 2 m above ground |
| `Humidity (%)` | Relative humidity 2 m above ground |
| `Wind Speed (m/s)`, `Wind Speed (mph)` | Wind speed 10 m above ground |

Fahrenheit and mph are calculated with pandas from the metric values.

### HTTP API

```bash
uvicorn weather_pipeline.api:app
```

| Endpoint | Returns |
|---|---|
| `GET /weather` | Latest reading of each city as JSON, with the time it was observed |
| `GET /weather.csv` | The CSV as a download |
| `GET /charts/{metric}.png` | Chart of `temperature`, `humidity` or `wind` |

Interactive docs are at <http://localhost:8000/docs>. The API only reads stored data, so run
`weather-pipeline` at least once before.

## How it works

```
city names ─> Geocoder ─┐
                        ├─> WeatherConnector ─> pandas ─> CSV + chart
predefined cities ──────┘          │
                                   └─> SQLite history ─> HTTP API
```

| Module | Responsibility |
|---|---|
| `connectors/base.py` | The contracts a data source must fulfil |
| `connectors/open_meteo.py` | Open-Meteo implementation and response validation |
| `http_client.py` | Timeout, retries and error translation, shared by all connectors |
| `cities.py` | Predefined cities and lookup by name |
| `processing.py` | Unit conversion and ranking |
| `storage.py` | CSV export and SQL history |
| `pipeline.py` | Collect, store, process |
| `cli.py`, `api.py` | Entry points |

## Design decisions

- **One request for all cities.** Open-Meteo accepts many coordinates per call, which spares its
  rate limit.
- **Retries only for transient failures.** 429 and 5xx responses are retried with exponential
  backoff, honouring `Retry-After`. Other errors fail at once, with the reason given by the API.
- **Responses are validated, units included.** Open-Meteo reports wind in km/h by default. If the
  unit or the schema ever changes, the reading is rejected instead of exported wrong.
- **A bad city does not stop the run.** Unknown cities and invalid readings are logged and skipped.
  The command exits with code 1 only when there is no data at all or the API is unavailable.
- **Storing is idempotent.** Readings are keyed by city and observation time, so running twice never
  duplicates them.
- **New sources are cheap to add.** The pipeline depends on the `WeatherConnector` protocol, not on
  Open-Meteo. A new provider is one class that reuses `JsonHttpClient`.

Known limitation: a name shared by several places, such as Paris, resolves to Open-Meteo's best
match.

## Development

```bash
pytest
ruff check . && ruff format --check .
mypy
```

Tests never touch the network. CI runs the same checks on every push.
