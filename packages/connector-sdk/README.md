# connector-sdk

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

The reusable base of every connector. It knows HTTP, not any particular API: a connector adds the
URLs, parameters, response validation and the mapping to its project's models.

| What | How |
|---|---|
| Timeout | On every request |
| Retries | Only what can recover: connection errors, timeouts, 429 and 5xx. Exponential backoff, honouring `Retry-After`. Only GET, which is safe to repeat |
| Rate limit | Optional client-side limit (`max_requests_per_second`), plus the API's own 429 |
| Logs | One line per call: method, URL, status, duration |
| Errors | Typed: `UpstreamUnavailableError` (retrying failed), `UpstreamRejectedError` (4xx), `InvalidResponseError` (broken contract) |
| Authentication | Any `requests` auth (API key, bearer, OAuth), when a connector needs it |

```python
from connector_sdk import HttpClient, RetryPolicy

client = HttpClient(timeout_seconds=10, retry=RetryPolicy(max_retries=3), max_requests_per_second=5)
data = client.get_json("https://api.example.com/items", {"page": 1})
```

```bash
uv run pytest && uv run ruff check . && uv run mypy
```
