# connector-open-meteo

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

Connector to [Open-Meteo](https://open-meteo.com): current conditions and geocoding.

By default it calls the free API, which Open-Meteo allows "only [...] for non-commercial purposes"
([terms](https://open-meteo.com/en/terms)). For commercial use, pass a key: forecasts then go to
`customer-api.open-meteo.com` with the key in the `x-api-key` header (Open-Meteo accepts it there or as `apikey`; a header never shows in a URL or its logs), the [pricing](https://open-meteo.com/en/pricing)
page's endpoint, and geocoding to `customer-geocoding-api.open-meteo.com` (its
[docs](https://open-meteo.com/en/docs/geocoding-api): "The server URL requires the prefix
customer-"); the quotas should be the plan's. `forecast_url`, `geocoding_url` and
`geocoding_api_key` override each part, e.g. for a self-hosted server.

It knows Open-Meteo and nothing about the project using it. HTTP (timeouts, retries, rate limits,
logs) comes from [`connector-sdk`](../connector-sdk); the project maps the answers to its own
models in an adapter.

| Owns | Does not own |
|---|---|
| URLs and query parameters: the free hosts by default; `api_key`, `forecast_url`, `geocoding_url` and `geocoding_api_key` to change them. A key travels in the `x-api-key` header: never in a URL, a log line or an error message | HTTP: the SDK |
| The free tier's limits, kept under on this side per client: 5 requests a second; fewer than 600 calls a minute, 5,000 an hour and 10,000 a day, and at most 300,000 in any 31 days (`FREE_TIER_QUOTAS`, from Open-Meteo's terms and pricing). A commercial plan passes its own (`quotas=`) | |
| What a call weighs: Open-Meteo counts each place in a request as at least one call (`forecast_weight`), so a request for 10 places spends 10; a geocoding search spends one | |
| The response contract: fields and types, strictly (`"12.5"` is not a number, a time must be the Unix timestamp asked for) | Whether values are plausible: the project decides |
| Units: asks for °C and m/s (`temperature_unit=celsius`, `wind_speed_unit=ms`), converts °F, km/h, mph and knots | The project's models (`City`, `WeatherReading`) |
| One request for many points, each answer matched to its place by `location_id` (answers that do not map one to one are all refused); one unusable answer never discards the others | |
| Current conditions as Open-Meteo gives them: weather-model values, not station measurements, valid at `current.time` ("the moment at which the data is valid", its docs); observed, not documented, to be the latest 15-minute step at or before the request (01:45 for a request at 01:59); the docs' 15-minute `interval` looks back from it. An answer on any other step (`current.interval` not 900 s), with NaN or infinity, or a time out of range is unusable | |
| Geocoding: the GeoNames id, country, region and feature code of each match, so namesakes stay apart. A qualifier ("Vermont", "VT", a country) goes after a comma in the name and a country code alongside, as Open-Meteo documents; only populated places by default (GeoNames class P), never parks, dams or airports; results in Open-Meteo's order; names under 2 characters match nothing, without a request | Which match is the one meant: the project decides |
| Open-Meteo's failures: its `reason` in the error when safe to repeat; a 429 with `Retry-After`, or a commercial key's 403 "over quota", is a spent quota; a 429 without (too many requests at once) is retried with jitter; a read timeout is not (the first request may still be queued); one request in flight at a time on the free API, as its docs advise (`max_concurrent_requests` for a plan's own); every call within `deadline_seconds` (30 s) | |

```python
from open_meteo import Coordinates, OpenMeteoClient, create_http_client

client = OpenMeteoClient(create_http_client(timeout_seconds=10, max_retries=3))
# Commercial: OpenMeteoClient(create_http_client(10, 3, quotas=PLAN_QUOTAS), api_key=KEY)
conditions = client.current_conditions([Coordinates(35.6895, 139.6917)])
places = client.search_places("Springfield", limit=5, country_code="US", qualifier="Vermont")
```
