# connector-open-meteo

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

Connector to [Open-Meteo](https://open-meteo.com): current conditions and geocoding. No API key.

It knows Open-Meteo and nothing about the project using it. HTTP (timeouts, retries, rate limits,
logs) comes from [`connector-sdk`](../connector-sdk); the project maps the answers to its own
models in an adapter.

| Owns | Does not own |
|---|---|
| URLs and query parameters | HTTP: the SDK |
| The free tier's limits, kept under on this side per client: 5 requests a second; fewer than 600 calls a minute, 5,000 an hour and 10,000 a day, and at most 300,000 in any 31 days (`FREE_TIER_QUOTAS`, from Open-Meteo's terms and pricing) | |
| What a call weighs: Open-Meteo counts each place in a request as at least one call (`forecast_weight`), so a request for 10 places spends 10; a geocoding search spends one | |
| The response contract: fields and types, strictly (`"12.5"` is not a number, a time must be the Unix timestamp asked for) | Whether values are plausible: the project decides |
| Units: asks for °C and m/s, converts °F, km/h, mph and knots | The project's models (`City`, `WeatherReading`) |
| One request for many points; one unusable answer never discards the others | |
| Current conditions as Open-Meteo gives them: weather-model values valid at the start of the current 15-minute step, not station measurements | |
| Geocoding: the GeoNames id, country, region and feature code of each match, so namesakes stay apart. A qualifier ("Vermont", "VT", a country) goes after a comma in the name and a country code alongside, as Open-Meteo documents; only populated places by default (GeoNames class P), never parks, dams or airports; results in Open-Meteo's order; names under 2 characters match nothing, without a request | Which match is the one meant: the project decides |
| Open-Meteo's failures: its `reason` in the error when safe to repeat; a 429 with `Retry-After` is a spent quota, one without (too many requests at once) is retried with jitter; at most 5 requests in flight | |

```python
from open_meteo import Coordinates, OpenMeteoClient, create_http_client

client = OpenMeteoClient(create_http_client(timeout_seconds=10, max_retries=3))
conditions = client.current_conditions([Coordinates(35.6895, 139.6917)])
places = client.search_places("Springfield", limit=5, country_code="US", qualifier="Vermont")
```
