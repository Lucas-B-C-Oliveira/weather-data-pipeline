# connector-sdk

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

The reusable base of every connector. It knows HTTP, not any particular API: a connector adds the
URLs, parameters, response validation and the mapping to its project's models.

The Open-Meteo connector uses only the HTTP client (timeout, retries, rate limit, logs).
Pagination, sync state and OAuth are here for the next connectors, proven by tests against fake
APIs.

| What | How |
|---|---|
| Timeout | On every request |
| Retries | Only what can recover: connection errors, timeouts, 429, 500, 502, 503 and 504. Exponential backoff, or the wait `Retry-After` asks for (up to `max_wait_seconds`). Only GET, which is safe to repeat |
| Rate limit | Optional: `max_requests_per_second` spaces calls out; `call_budget` (`CallBudget` of `Quota`s, per minute, hour, day...) refuses a call before it is sent once a quota is spent. Both count every attempt. In the process's memory |
| Logs | One line per attempt: method, URL (secret parameters masked), status or error, duration, attempt number, wait before the next. OAuth's token requests, and its one repeat after a 401, are logged by the OAuth module in a line of their own, and not counted by the limits below |
| Errors | Typed: `UpstreamUnavailableError` (unreachable, 429 or 5xx; the transient ones retried first), `QuotaExhaustedError` (the budget is spent, nothing sent), `UpstreamRejectedError` (4xx other than 429), `InvalidResponseError` (broken contract) |
| Authentication | Any `requests` auth (API key, bearer...), when a connector needs it |
| OAuth 2.0 | `ClientCredentialsAuth`, `RefreshTokenAuth`: token cached, renewed before it expires and after a 401 (the request is repeated once), rotated refresh tokens kept. Secrets never logged |
| Pagination | `CursorPaginator`, `OffsetPaginator`, `PageNumberPaginator`, `LinkHeaderPaginator` (RFC 8288): a page is requested only when iteration reaches it. Yields items, or pages with `next` to resume from |
| Incremental sync | `StateStore`: one checkpoint per stream (highest `updated_at`, next cursor...). `JsonFileStateStore` saves atomically. Advance it only after a page is handed off: a failure repeats at most that page, never skips one |

```python
from connector_sdk import HttpClient, RetryPolicy

client = HttpClient(timeout_seconds=10, retry=RetryPolicy(max_retries=3), max_requests_per_second=5)
data = client.get_json("https://api.example.com/items", {"page": 1})
```

A connector that pages through an OAuth API and resumes where the last run stopped:

```python
from connector_sdk import ClientCredentialsAuth, CursorPaginator, JsonFileStateStore, OAuth2Client

auth = ClientCredentialsAuth(OAuth2Client(TOKEN_URL, CLIENT_ID, CLIENT_SECRET), scope="read")
state = JsonFileStateStore("state.json")
tickets = CursorPaginator(
    HttpClient(auth=auth), URL, items="data", next_cursor="next", start=state.get("tickets")
)
for page in tickets.pages():
    sink.write(page.items)
    state.set("tickets", page.next)  # only after the page is handed off
```

```bash
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run mypy
```
