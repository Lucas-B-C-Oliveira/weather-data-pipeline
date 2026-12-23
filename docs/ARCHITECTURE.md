# Architecture

How the Weather Data Pipeline is built, and why, in more detail than the [README](../README.md), which has the overview ([Beyond the exercise](../README.md#beyond-the-exercise)).

## The workspaces

An ETL pipeline: **extract** the weather (`collect/`), **transform** it with pandas (`process/`),
**load** it into a CSV and charts (`export/`) and PostgreSQL (`storage/`).

| Workspace | What it is |
|---|---|
| [`apps/api`](../apps/api) | The exercise's script, the pipeline and the REST API ([its README](../apps/api/README.md)) |
| [`apps/web`](../apps/web) | Ranks the cities, collects new ones, shows each city's history and every collection; it only talks to the API |
| [`packages/connector-sdk`](../packages/connector-sdk) | The reusable base of every connector: HTTP, pagination, incremental sync, OAuth 2.0 |
| [`packages/connector-open-meteo`](../packages/connector-open-meteo) | The Open-Meteo connector: it knows Open-Meteo, not this project |
| [`packages/file-naming`](../packages/file-naming) | One naming rule for every generated file ([File names](#file-names)) |
| [`packages/charts`](../packages/charts) | Bar charts behind a port; matplotlib is one adapter ([Swappable libraries](#swappable-libraries)) |

The script runs collect → process → export, straight to `weather_data.csv`. The API stores what it
collects; every read ranks the stored readings with pandas. The web app is not a step of the
pipeline but its consumer, downstream: it reads only the API.

## Why it is built this way

| Decision | Why |
|---|---|
| **Extract, transform and load as separate steps (ETL)** | Each step changes for its own reason: a new source touches only `collect/`, a new metric only `process/`, a new format only `export/`. Each is tested alone |
| **Store what was collected, transform on read** | A new ranking, unit or format works on every past reading, with no need to collect again |
| **SDK → connector → adapter** | HTTP problems are solved once, in the SDK, for every API. A connector knows one API and fits any project. Only the adapter knows ours. A new source is one connector plus one adapter |
| **Every library behind a boundary** | matplotlib, requests and PostgreSQL sit behind ports (pandas behind two files); swapping one touches its adapter, or those two files; tests use fakes, with no network |
| **A city is its GeoNames id, never its name** | Names repeat (ten Cambridges, a dozen Springfields). `cities` is keyed by `geonames:<id>` (Open-Meteo's geocoding id, the GeoNames id as observed; Open-Meteo documents only a "Unique ID") (a city stored before ids existed keeps `legacy:<name>` until a run resolves a place of that name within 25 km and stores its weather), readings point to it, and each run keeps which place every name became and up to 4 other places it could have meant. Without a qualifier Open-Meteo's first populated place wins (or the first bearing exactly that name, when not far smaller), visibly, rather than failing: the exercise asks for any city by name, and the run says how to pick another ("Springfield, Illinois") |
| **PostgreSQL with plain SQL, Alembic migrations** | Every query is visible and tunable, with no ORM in between. Schema changes are versioned, and each one has a downgrade; four lose data on the way down (0001's drops every table), which the old schema cannot hold (0002 deletes every reading flagged suspect and drops `issues`; 0004 drops the `cities` table with every GeoNames id, region and country name, and each run's `resolutions`, and keeps one reading per name and time; 0007 drops `resolves_by_name`). 0008's upgrade deletes readings that are not numbers; its downgrade only drops its checks. 0009's upgrade clears `resolves_by_name` for cities a prefix found under another name; its downgrade changes nothing |
| **One OpenAPI contract, typed client generated from it** | The web app's types are generated from the API's OpenAPI document, and CI fails if either is out of date: a breaking API change breaks the build, never production |
| **Docker for the services, every version pinned** | PostgreSQL, the API and the web app run in the same images on every machine; CI runs the same pinned tools (uv, pnpm) directly. Updates arrive on purpose: Dependabot for packages, images and Actions, by hand for the runtimes |

## What is checked in every response

Open-Meteo is trusted for nothing, but a doubtful value is never silently dropped either.

```mermaid
flowchart LR
    IN(["Open-Meteo answer<br/>for one city"]):::ext --> U{"Usable?<br/>fields, types,<br/>units, one per city"}
    U -- no --> BAD["🔴 <b>Unusable</b><br/>not stored;<br/>listed in the run's failures"]:::bad
    U -- yes --> PL{"Plausible?<br/>range, age,<br/>distance"}
    PL -- no --> SUS["🟡 <b>Suspect</b><br/>stored and served,<br/>with the reasons"]:::warn
    PL -- yes --> OK["🟢 <b>OK</b><br/>stored and served"]:::ok

    classDef ext fill:#475569,stroke:#334155,color:#fff
    classDef bad fill:#dc2626,stroke:#b91c1c,color:#fff
    classDef warn fill:#d97706,stroke:#b45309,color:#fff
    classDef ok fill:#16a34a,stroke:#15803d,color:#fff
```

| Case | Example | What happens |
|---|---|---|
| **OK** | Plausible values, current, for the right place | Stored and served with `quality.status: "ok"` |
| **Suspect** | Humidity 140 %, temperature outside -90 to 60 °C (Earth's records, -89.2 and 56.7 °C, with a margin), a reading 5 hours old or in the future, data for a point 300 km away | **Kept**, stored and served with `quality: {"status": "suspect", "issues": [...]}` (a reading stamped more than 30 minutes in the future stays in the history but never becomes the city's latest). The web app marks the row and shows why |
| **Unusable** | A missing field, a value that is not a number (strictly: not even "12.5" as text), an unknown unit, NaN or infinity, a value beyond ±1,000,000 (a corrupted number, not a doubtful one), a time out of range, values on another step than 15 minutes, answers that do not map one to one to the cities asked (`location_id`) | Not stored: it has no value to show. Reported in the run's `failures`, with the reason |

Known unit changes are converted instead of rejected: °F to °C, km/h, mph and knots to m/s.

## The web app, in depth

| What | How |
|---|---|
| **Units** | °C, °F or both; m/s, mph or both, kept in cookies so pages render in them from the first byte. The API draws the chart and writes the CSV in them; the exercise's `weather_data.csv` always keeps its six columns, then the time its values are valid for |
| **Freshness** | Every reading's age: fresh up to 30 minutes (the current or the previous 15-minute interval of Open-Meteo's model data), ageing, then stale after 3 hours. The API judges it on every request; the badge starts from that and keeps ageing in the browser, and says "stale" in words |
| **Mixed ages, never "right now"** | The summary, the ranking and its chart use one rule by default: only readings from the last 3 hours (`max_age_minutes=180`). The summary says when their values are valid and counts the older ones it leaves out. "All" shows every city, each with its age; in the chart, a city over 3 hours old has its age in its label ("Paris · 17 h old"), explained under the chart and in the caption. Why: hiding old cities for good would lose data the reader collected, while ranking them unmarked would pass old weather as current |
| **Collections, as audit records** | Each city a collection asked for, what came back and why anything failed |
| **Fast, without hammering the API** | The pages' reads (ranking, collections, a city's readings) are cached by Next.js (`"use cache"`). A collection from the app expires them at once (`updateTag`). One made elsewhere is not announced: once a cached answer is a minute old, the next visit still sees it and refreshes it in the background, and the following one sees the new readings; an answer 10 minutes old is never shown. Not cached: the chart image and the CSV download, asked of the API on every request, and the check `proxy.ts` makes before a city page (a city found with readings is remembered for a minute) |
| **Any screen, dark or light** | On a phone the ranked metric keeps its column and the others move under the city. A city's name stays on one line, cut with an ellipsis if it must (the full name in its tooltip), and the place that tells namesakes apart goes on a quiet second line. The API draws the chart for either theme |

## SDK, connectors and adapters

Getting data from an external API takes three layers, each knowing a little more about this
project, and nothing about the layer above it. A new source is one connector plus one adapter.

```mermaid
flowchart LR
    SDK["<b>packages/connector-sdk</b><br/>knows HTTP<br/><i>timeouts · retries · weighted quotas<br/>logs · typed errors<br/>pagination · sync state · OAuth 2.0</i>"]:::sdk
    OMC["<b>packages/connector-open-meteo</b><br/>knows Open-Meteo<br/><i>URLs · parameters<br/>response contract · units</i>"]:::conn
    AD["<b>collect/adapters/open_meteo.py</b><br/>knows this project<br/><i>City · WeatherReading<br/>data quality · run failures</i>"]:::adapter
    NEXT["<b>connector-‹next source›</b><br/><i>another weather API</i>"]:::next
    NAD["<b>its adapter</b>"]:::next

    SDK --> OMC --> AD
    SDK -.-> NEXT -.-> NAD

    classDef sdk fill:#475569,stroke:#334155,color:#fff
    classDef conn fill:#2563eb,stroke:#1d4ed8,color:#fff
    classDef adapter fill:#059669,stroke:#047857,color:#fff
    classDef next fill:transparent,stroke:#94a3b8,stroke-dasharray:5 5
```

What the SDK offers, and what Open-Meteo uses of it:

| Capability | Open-Meteo | For the next connectors |
|---|---|---|
| HTTP client: connect and read timeouts, retries with backoff and `Retry-After`, client-side rate limit and a weighted quota budget (a call can weigh more than one), one log line per attempt that ends in an answer or a network error (not one cut by the deadline, over the size cap or refused at a redirect), typed errors whose message never carries the query, and of the API's answer only a short reason that quotes nothing sent (Open-Meteo's `reason`); a deadline on every call, sessions lent one request at a time (the idle ones capped), an optional cap on requests in flight, a cap on decoded response size, `close()` | ✅ Uses it, with the free tier's quotas, one call per place in a request | ✅ |
| Pagination: cursor, offset, page number, `Link` header (RFC 8288). A page is requested only when iteration reaches it; a cursor or `next` link back to a page already read raises instead of looping, and with a total, a short page midway is not the end | One request answers every city: no pages | ✅ |
| Incremental sync: one checkpoint per stream, saved atomically and only after the sink has the items (as Singer and dlt do). A page's `checkpoint` survives the end of a run, so the next one asks only for what came after, re-reading at most the last page. `Watermark` keeps the highest `updated_at` handed off, asks from it inclusively and drops, by key, what it already delivered. Caveats: an offset or a page number may skip or repeat items if the list changed; a watermark never skips one only if the API filters inclusively and sorts ascending (checked), and paging by offset while items change can still skip one | "Current" weather has no history to sync | ✅ |
| OAuth 2.0: client credentials and refresh token. Bearer tokens only (RFC 6749 §7.1), reused until shortly before they expire (half their life if short-lived). After a 401, the HTTP client gets a new token and makes one more attempt, counted, rate limited and logged like any other; rotated refresh tokens kept; token requests logged; secrets never logged | No authentication | ✅ |

The last three are proven by tests against fake APIs (`packages/connector-sdk/tests`).

## Swappable libraries

| Library | Boundary | Replacing it means |
|---|---|---|
| matplotlib | `ChartRenderer` port in `packages/charts`; `MatplotlibRenderer` is the adapter | Writing another adapter |
| pandas | Used only inside `process/report.py` (and `export/csv.py`, which writes the DataFrame as the exercise asks); everything else gets typed `ReportRow`s | Rewriting those two files |
| requests | Used only inside `packages/connector-sdk` | Rewriting the SDK's `HttpClient` |
| PostgreSQL (psycopg) | `WeatherRepository` port; `PostgresWeatherRepository` is the adapter, and its errors become `DatabaseUnavailableError` | Writing another repository and its migrations |

## File names

Every generated file (CSV, PNG, SVG) is named by one rule, in `packages/file-naming`:

```
weather-chart_2026-12-22_15-30-45_humidity-ranked-asc_k3f9x2.png
└─function──┘ └──date──┘ └─time─┘ └──────action─────┘ └─id─┘
```

| Part | Example | Meaning |
|---|---|---|
| function | `weather-chart` | What produced the file |
| date, time | `2026-12-22_15-30-45` | When, in UTC; `-` instead of `:`, which Windows forbids |
| action | `humidity-ranked-asc` | What the file holds |
| id | `k3f9x2` | 6 random characters (2 billion combinations): two files from the same second practically never collide |

The one exception is the script's `weather_data.csv`, whose name the exercise sets.

## Integration problems, in depth

The README gives one paragraph per problem. This is the detail, and where each one lives.

### Rate limits, both ways

Where: `packages/connector-sdk`, `packages/connector-open-meteo`, `apps/api/src/weather/api/rate_limit.py`.

**Calling Open-Meteo.** Its terms allow fewer than 600 calls a minute, 5,000 an hour and 10,000 a day; its pricing page lists 300,000 a month for the free tier, and says today that monthly limits are not enforced yet ("Until it is available, monthly limits are not enforced", about a usage portal still in development).

A request is weighed: Open-Meteo counts each place in it as at least one call, so the weather of 10 cities, fetched in one request, spends 10. Each name not predefined adds one geocoding search, its qualifier sent along, or two when the first search, sending a two-letter qualifier as a state or region, finds no place that fits and the code is tried again as a country ("Haifa, IL"). Each search counts as one call, since Open-Meteo states no weight for them.

Requests are spaced at 5 a second. A call that would not fit in the minute, the hour, the day or any 31 days is refused before it is sent (`QuotaExhaustedError`): a `503` with `Retry-After` on `/v1/locations`; in a collection, a failure of each city it hits, recorded in the run. Waiting hours inside a request helps no one, and Open-Meteo reserves the right to block clients that misuse it. Every attempt is charged, retries included. The count lives in the process's memory, so a restart or another process on the same address is not counted. `Retry-After` is honoured.

The free API is for non-commercial use only. For commercial use the connector takes an API key and sends both services to their customer hosts; the API then counts no quota of its own and leaves the plan's monthly allowance to Open-Meteo. The key travels in the `x-api-key` header, never in a URL. A key over its monthly allowance (Open-Meteo's 403 "over quota", documented in its `docs/api-rate-limiting.md`) is a spent quota.

**Serving.** At most 10 collections and 30 place searches (`/v1/locations`) a minute across all callers, then `429` with `Retry-After`: each one spends Open-Meteo's quota. A request refused before it starts takes no slot: a `422`, a `HEAD`, a `503` because the database is down or the server is too busy. Once a collection or a search starts, it keeps its slot even if no call goes out (the connector's own quota count can refuse every call before sending it). The limit is global, not per IP: behind Docker every caller shares one IP; per-client limits belong to a production gateway. Reads of our own data are not limited.

### Timeouts and retries

Where: `packages/connector-sdk`, `apps/web/src/lib/api/resilient-fetch.ts`.

Every call has two timeouts: 3.05 s to connect (requests' advice) and the configured one for the answer.

Retried: every network error (a refused or reset connection, a TLS failure too, even one that cannot recover, such as a bad certificate), timeouts, and 429, 500, 502, 503, 504. The wait is an exponential backoff or the one `Retry-After` asks for (up to 30 s), plus a small random delay when the connector sets one (Open-Meteo's does, up to 0.25 s; the SDK's default is none). A 429 that carried `Retry-After` and still stands at the end, or asks for a longer wait, is a spent quota (`QuotaExhaustedError`, carrying that wait). Any other 5xx (501, 505...) is the server's lasting answer and fails at once as unavailable; a 4xx fails at once as rejected. 408, 522 and 524 are not retried.

Open-Meteo processes one free request per client at a time and rejects more than 5 in flight with a 429 without `Retry-After`. So its connector sends one at a time (a plan's own number with a key) and never retries a read timeout, which could duplicate a request still in its queue.

Every call has a deadline (10 s in the API, 30 s by default in the connector), waits and retries included. A watchdog shuts the request's socket down when it passes, so a server dripping its headers or a body that never decodes cannot stretch it. Waits for a free slot and for the rate limiter stop there too, and a call that cannot get them in time spends nothing. An OAuth token request is cut at the deadline too, but the call's quota is charged before the token is fetched. The watchdog works through an HTTP(S) proxy too.

What the deadline does not cover: DNS resolution (a resolver that does not answer can make a call outlast it by the resolver's own timeout, about 10 s with glibc's defaults), and the connect phase across several IP addresses (each address gets the full connect timeout).

A body is capped as it is decoded (2 MiB for Open-Meteo), so a small gzip that decodes to gigabytes is refused.

The web app retries its own reads of our API, more briefly: twice at most, on network errors and 429, 502, 503, 504 (a 500 from our own API is a bug, not a blip), waiting at most 5 s for `Retry-After`. Never a timeout, a cancelled request or a write: retrying a collection would collect twice.

### Data freshness

Where: `collect/quality.py`, `process/freshness.py`, `storage/`.

Judged twice. At collection, a reading already old or from the future is flagged in `quality`. On every read, each reading gets its age now (`freshness`: fresh up to 30 minutes, ageing, stale after 3 hours), so a reading collected fresh is never served as current hours later.

A reading stamped more than 30 minutes ahead of the server's clock is kept and flagged, but never becomes a city's latest reading (the history lists it, `stale`). A value whose °F or mph would not be a finite number fails its city. `max_age_minutes` ranks only recent readings; the CSV says when each row's values are valid.

One row per city and 15-minute interval. Open-Meteo's current conditions are weather-model values for a 15-minute step: the latest step at or before the request, as observed (15-minutely model data in Central Europe and North America, interpolated from hourly data elsewhere). Its models run again every 1 to 6 hours.

### Slow or frozen dependencies

Where: `packages/connector-sdk`, `api/bulkhead.py`, `storage/repository.py`.

Every call to Open-Meteo has a deadline (10 s), and a collection starts no new call after 10 s (`WEATHER_COLLECTION_TIME_LIMIT_SECONDS`); the names not reached fail, saying why.

The two routes that call Open-Meteo run on 8 threads of their own, and charts draw on 2 of their own, so a hung Open-Meteo or a burst of charts does not hold the threads `/health` and the reads use while they wait or draw. Each chart request still reads the city names from the database on a shared thread before it queues for a drawing thread.

A collection is bounded end to end at 55 s, plus any DNS resolution: up to 5 s waiting for a thread (past that, `503` with `Retry-After`), its first database read (5 s for a connection, 10 s for the transaction), Open-Meteo (no new call after 10 s, the last within 10 s) and its save (5 + 10 s).

A database connection found dead (a restart) is retried on another, for reads and for a save not yet committed. A failed COMMIT never is: the transaction's status is asked on another connection (`pg_xact_status`). Committed is answered `201`, aborted a plain `503`, and a COMMIT still in progress is asked about again until the step ends. Each database step (the first read, the save) has one 15 s deadline covering its retries and that check. When it still cannot tell whether the run was stored, the answer is a `503` with `Location: /v1/collection-runs/{id}`, to check before collecting again.

The database connection has libpq keepalives and `tcp_user_timeout` to notice a vanished server, `statement_timeout` (5 s) and `lock_timeout` (2 s) to stop a runaway statement, and a 10 s watchdog that ends a transaction a frozen server never answers (`503`). A value that is not a number (NaN, infinity) is refused, by the connector and by the database (migration 0008).

### Partial failures and idempotent loads

Where: `collect/collector.py`, `storage/repository.py`.

One bad city never sinks the rest: unknown names, invalid data and outages become the run's `failures`, with the reason.

Re-collecting within the same 15-minute step updates the reading instead of duplicating it (`ON CONFLICT` upsert), and two collections running at once write in the same order, so they never deadlock. A retried `POST` is a new run: it collects again and spends quota again.

### Cities by id, not by name

Where: `collect/cities.py`, `collect/collector.py`.

Every city has its GeoNames id: two Springfields are two cities, in the database, the API, the CSV and the web app. A city stored before ids existed keeps `legacy:<name>` until a run resolves a place of that name within 25 km and stores its weather, which moves its history to the GeoNames id; while the geocoder is unreachable it is collected under its legacy id.

A name is geocoded, its qualifier sent along. Open-Meteo's first populated place that fits it is collected, or the first bearing exactly that name when it is not far smaller (a tenth of the population; Open-Meteo matches names by prefix). Parks, dams and airports are left out. A name needs 2 characters before any comma, as Open-Meteo finds nothing shorter.

A city bearing another name than the one asked ("Spri" found Springfield) is named bare only if its own name already finds it (a predefined city, or one collected by its own name), and the run says so (`name_matches_query`). The run records which place each name became and up to 4 other places it could have meant (some may bear a longer name, found by prefix). "Springfield, Illinois" or "Cambridge, US" picks one. A predefined name skips geocoding, and a geocoded place with a predefined id ("Moskva") is that city.

`GET /v1/locations` lists places in Open-Meteo's order, except that the place a run would collect for the name goes first (`exact_name_first`). It does not skip geocoding for a predefined name, as a run does.

### Authentication

Where: `packages/connector-sdk`.

The SDK takes any `requests` authentication (API key, bearer token) and has OAuth 2.0 built in: client credentials and refresh token, renewed before expiry and after a 401. Its `Link` pagination and its redirects stay on the API's own origin, so credentials and an API key never go to another host. Open-Meteo's free API needs none and its commercial one takes a key (the `x-api-key` header). This API has none, by design.

### SQL, observability, HTTP

Where: `storage/`, `packages/connector-sdk`, `api/`.

Plain parameterised SQL: a `LATERAL` read of each city's latest reading, one row per city from the primary key backwards, upserts, `jsonb` for quality issues, `limit`/`offset` pagination.

One log line per attempt of every outgoing call that ends in an answer or a network error, retries included: method, URL (secret parameters masked), status or error, duration, attempt number and the wait before the next one. An attempt cut by the deadline, a body over the size cap or a refused redirect raises its typed error without a line of its own. A failure is reported in a few words: host and path, the status and its standard phrase; never the query or credentials, and of the API's answer only a short reason that quotes nothing sent (Open-Meteo's `reason`). The first 200 characters of the answer go only to the server's log. The script prints outcomes, one line per failure reason with how many cities it hit. Every collection records what was asked, what came back and what failed.

HTTP: plural resources, `201` with `Location`, versioned paths (`/v1`), pagination. RFC 9457 errors: `400` malformed JSON, `413` body too large, `415` not JSON, `422` invalid fields (each one listed, an unknown field in a body included), `404`, `405` with `Allow`, `429` with `Retry-After`, `502` when Open-Meteo fails a place search, `503` when the database is unreachable, Open-Meteo's quota is spent on a place search (with `Retry-After` when the wait is known), or the server is busy or shutting down (with `Retry-After`). A collection answers `201` and records what Open-Meteo did to each city. `HEAD` wherever `GET` (on `/v1/locations` it calls nothing and takes no rate-limit slot). City names, `name`, `city` and `city_id` refuse control characters (NUL, tab, line breaks) and lone surrogates: `422`, before any call. OpenAPI 3.1 with examples, CORS.

### Security, licence, configuration

Where: `api/security.py`, `apps/web/next.config.ts`, `.github/workflows/ci.yml`, `attribution.py`, `config.py`, `apps/web/src/env.ts`.

No secret in the repository: `.env` (git-ignored) holds the only one, generated on the first run; test databases have none. Every port listens on 127.0.0.1. Security headers on every response of the API, errors included, and of the web app; a Content Security Policy on both. The API reference (`/docs`) gets its own, allowing only Scalar's pinned script (by URL and SRI hash) and its inline start-up script (by hash). Request bodies are capped at 64 KiB by FastAPI's `max_body_size`, counting the bytes actually received, and a body declared larger is refused at once. Production containers run as a non-root user, and the API's uses psycopg's C implementation built against the system's libpq, as psycopg advises for production (the development containers, `pnpm dev`, run as root, to write the source synced into them). CI fails on any known vulnerability in a dependency, except one, ignored on purpose: GHSA-rr9w-vmjp-9cg9, a Pillow crash when `ImageMath` processes a crafted TIFF; this project never opens an image (it only writes PNGs) and no fixed Pillow exists yet.

Weather data by Open-Meteo.com and locations from GeoNames, both CC BY 4.0. For the UK and Ireland, Open-Meteo's default models are the UK Met Office's, CC BY-SA 4.0, credited too (Open-Meteo's terms call all its data CC BY 4.0, its UK Met Office page says CC BY-SA). This project converts units and ranks cities. Every chart prints the credit; every API answer carrying the data links the licence and both sources (`Link`, `rel="license"` and `rel="via"`), a header the web app's CSV and chart downloads keep; the web app's footer says it, and the script prints it. The CSV keeps the exercise's columns only, since a credit row would be read as data: the README is its credit.

Every setting comes from the environment, validated at start-up: `WEATHER_*` for the API (pydantic-settings; `.env.example` lists them) and T3 Env in the web app, which keeps server variables out of the browser. The script checks its settings and its output folder before any call, and says what is wrong in one line.

## Known limitations, in depth

- **Model values, not measurements.** Open-Meteo's current conditions are a weather model's values for a 15-minute step, from models that run every 1 to 6 hours. The project says how old each value is; it cannot make it fresher than the models.
- **The free API is for non-commercial use.** Commercial use needs a key (`WEATHER_OPEN_METEO_API_KEY`), which switches to the customer hosts; Open-Meteo then counts the plan's allowance itself.
- **The quota is counted per process.** In memory: a restart, or another process calling from the same address, is not counted. Open-Meteo's own count is the one that matters.
- **A name's first populated place is taken, unless the exact name is not far smaller.** Open-Meteo does not document the order of its results, and it matches names by prefix. A smaller exact namesake, or one with no population recorded, is not preferred ("Frankfurt" gives Frankfurt am Main, "Springfield, New Jersey" Springfield Township); every run lists the other places the name could mean, and a qualifier picks one.
- **Incremental sync is at least once.** A failed run repeats at most the last page handed off. It never skips an item when it resumes from a cursor, a `Link` URL, or a watermark on an API that filters inclusively and sorts ascending; an offset or page number may skip or repeat items if the list changed. A state file is meant for one writer at a time. Open-Meteo uses none of it. The SDK's own list is in [its README](../packages/connector-sdk/README.md#known-limitations).
- **The API is open, and limited for everyone at once.** No authentication, and the limits on collections and searches are global, not per client. Both belong to a gateway in front of a production deployment.
- **The CSV carries no credit.** It keeps the exercise's columns; the credit is in the README, under every chart, in the API's `Link` headers, in the script's output and in the web app.
- **A legacy city can stay legacy.** A city stored before ids existed moves to its GeoNames id only when a run finds a place of its name within 25 km and stores its weather.
- **A city's id is Open-Meteo's, read as GeoNames'.** Open-Meteo documents its geocoding `id` only as a "Unique ID for this location"; today it is the GeoNames id (New York is 5128581 in both). If Open-Meteo ever renumbered, a geocoded place could be stored next to its predefined twin.
- **A collection's time is bounded, not exact.** At most 55 s from request to answer with the default settings (plus any DNS resolution), normally a few seconds. In production (`pnpm start`), on a stop uvicorn lets requests finish for 35 s, then the app starts no new collection and waits up to 20 s for those still running before it closes the database; Compose waits 60 s before killing it. A collection still running after that is cut off and not stored. The web app waits 60 s; if it stops waiting first, a collection the API received still finishes and is recorded.
- **The web app shows the place each name became, not the name as typed.** A collection's record lists the places; the name typed is in the API's `resolutions[].query`.
