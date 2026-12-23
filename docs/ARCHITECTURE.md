# Architecture

How the Weather Data Pipeline is built, and why. Start with the [README](../README.md); its [How it works](../README.md#beyond-the-exercise) section has the overview.

## Why it is built this way

| Decision | Why |
|---|---|
| **Extract, transform and load as separate steps (ETL)** | Each step changes for its own reason: a new source touches only `collect/`, a new metric only `process/`, a new format only `export/`. Each is tested alone |
| **Store what was collected, transform on read** | A new ranking, unit or format works on every past reading, with no need to collect again |
| **SDK → connector → adapter** | HTTP problems are solved once, in the SDK, for every API. A connector knows one API and fits any project. Only the adapter knows ours. A new source is one connector plus one adapter |
| **Every library behind a boundary** | matplotlib, requests and PostgreSQL sit behind ports (pandas behind two files); swapping one touches its adapter, or those two files; tests use fakes, with no network |
| **A city is its GeoNames id, never its name** | Names repeat (ten Cambridges, a dozen Springfields). `cities` is keyed by `geonames:<id>` (Open-Meteo's geocoding id, the GeoNames id as observed; Open-Meteo documents only a "Unique ID") (a city stored before ids existed keeps `legacy:<name>` until a run resolves a place of that name within 25 km and stores its weather), readings point to it, and each run keeps which place every name became and the other places it could have meant. Without a qualifier Open-Meteo's first populated place wins, visibly, rather than failing: the exercise asks for any city by name, and the run says how to pick another ("Springfield, Illinois") |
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
