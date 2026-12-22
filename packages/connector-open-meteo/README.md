# connector-open-meteo

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

Connector to [Open-Meteo](https://open-meteo.com): current conditions and geocoding. No API key.

It knows Open-Meteo and nothing about the project using it. HTTP (timeouts, retries, rate limits,
logs) comes from [`connector-sdk`](../connector-sdk); the project maps the answers to its own
models in an adapter.

| Owns | Does not own |
|---|---|
| URLs and query parameters | HTTP: the SDK |
| The free tier's limits: 5 calls a second, and 600 a minute, 5,000 an hour, 10,000 a day counted per client (`FREE_TIER_QUOTAS`) | |
| The response contract: fields and types | Whether values are plausible: the project decides |
| Units: asks for °C and m/s, converts °F, km/h, mph and knots | The project's models (`City`, `WeatherReading`) |
| One request for many points; one unusable answer never discards the others | |
| Geocoding: the GeoNames id, country and region of each match, so namesakes stay apart | |

```python
from open_meteo import Coordinates, OpenMeteoClient, create_http_client

client = OpenMeteoClient(create_http_client(timeout_seconds=10, max_retries=3))
conditions = client.current_conditions([Coordinates(35.6895, 139.6917)])
places = client.search_places("Lisbon", limit=5)
```
