# connector-sdk

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

The reusable base of every connector. It knows HTTP, not any particular API: a connector adds the
URLs, parameters, response validation and the mapping to its project's models.

The Open-Meteo connector uses only the HTTP client (timeout, retries, rate limit, logs).
Pagination, sync state and OAuth are here for the next connectors, proven by tests against fake
APIs.

| What | How |
|---|---|
| Timeout | Two on every request, as requests takes them: `connect_timeout_seconds` to connect (3.05 s by default, requests' advice) and `timeout_seconds` for the answer once connected (10 s). Neither bounds the whole call: retries and waits add to it |
| Retries | Only what can recover: connection errors, timeouts, 429, 500, 502, 503 and 504. Exponential backoff plus optional jitter (`jitter_seconds`), or the wait `Retry-After` asks for (up to `max_wait_seconds`). Only GET, which is safe to repeat. A 429 still standing after that is a spent quota (`QuotaExhaustedError`, with `retry_after_seconds`) when it carried `Retry-After`; one without is retried, or, with `retry_429_without_retry_after=False`, a spent quota at once |
| Connections | One pooled `requests.Session` per client: `pool_maxsize` connections kept per host (10 by default, as in requests; size it to the threads sharing the client), optionally `max_concurrent_requests` in flight at most. `close()`, or `with HttpClient(...) as client:`, releases them |
| Rate limit | Optional: `max_requests_per_second` spaces calls out; `call_budget` (`CallBudget` of `Quota`s, per minute, hour, day...) refuses a call before it is sent once it would not fit in a quota. A call can weigh more than one (`get_json(..., weight=2.5)`), for APIs that count a big request as several calls. Both count every attempt, retries and the repeat after a 401 included. In the process's memory |
| Logs | One line per attempt: method, URL (secret parameters masked, credentials dropped), status or error, duration, attempt number, wait before the next. OAuth's token requests get a line of their own, failed or not |
| Errors | Typed: `UpstreamUnavailableError` (unreachable, 429 or 5xx; the transient ones retried first), `QuotaExhaustedError` (the budget is spent, nothing sent; or the API's 429 above), `UpstreamRejectedError` (4xx other than 429), `InvalidRequestError` (a URL no request can go to, nothing sent), `InvalidResponseError` (broken contract). Their text is safe to show anyone: at most host and path, the status, a few words; never the query or credentials. Of the API's answer, only the reason a connector's `error_reason` reads from it, when it is at most 120 characters on one line and quotes nothing the request sent. `status` and `body_excerpt` (the answer's first 200 characters) keep the rest for logs |
| Authentication | Any `requests` auth (API key, bearer...), when a connector needs it |
| OAuth 2.0 | `ClientCredentialsAuth`, `RefreshTokenAuth`: the token is reused until shortly before it expires (or for half its life, if it is short-lived), only if it is a Bearer token (RFC 6749 §7.1). After a 401, a new token and one more attempt, counted and logged like any other. Client id and secret form-urlencoded into HTTP Basic (§2.3.1). Rotated refresh tokens kept. Token requests are not counted by the limits above: they go to the authorization server. Secrets never logged |
| Pagination | `CursorPaginator`, `OffsetPaginator`, `PageNumberPaginator`, `LinkHeaderPaginator` (RFC 8288): a page is requested only when iteration reaches it. Yields items, or pages with `next` and a `checkpoint` to resume from. A cursor or `next` link back to a page already read raises instead of looping; with a total, a short page midway is not taken for the end |
| Incremental sync | `StateStore`: one checkpoint per stream; `JsonFileStateStore` saves atomically. Save it only after the sink has the items (as Singer and dlt do): a failure repeats work, never loses it. A page's `checkpoint` survives the end of a run: the next one asks only for what came after, re-reading at most the last page. `Watermark` keeps the highest `updated_at` (or any growing field) handed off, asks from it inclusively and drops what it already delivered at that value, by key. Caveats: resuming from an offset or page number can skip or repeat items if the list changed; a watermark never skips one only if the API filters inclusively and sorts ascending (checked: out of order raises), and with offset paging items that change mid-run can still shift past it |

```python
from connector_sdk import HttpClient, RetryPolicy

client = HttpClient(timeout_seconds=10, retry=RetryPolicy(max_retries=3), max_requests_per_second=5)
data = client.get_json("https://api.example.com/items", {"page": 1})
```

A connector that pages through an OAuth API and, on its next run, asks only for what is new:

```python
from connector_sdk import ClientCredentialsAuth, CursorPaginator, JsonFileStateStore, OAuth2Client

auth = ClientCredentialsAuth(OAuth2Client(TOKEN_URL, CLIENT_ID, CLIENT_SECRET), scope="read")
state = JsonFileStateStore("state.json")
tickets = CursorPaginator(
    HttpClient(auth=auth), URL, items="data", next_cursor="next", start=state.get("tickets")
)
for page in tickets.pages():
    sink.write(page.items)
    state.set("tickets", page.checkpoint)  # only after the page is handed off
```

The same, on an API that filters by `updated_at` (inclusive) and sorts by it:

```python
from connector_sdk import Watermark

watermark = Watermark(state, "tickets", value=lambda t: t["updated_at"], key=lambda t: t["id"])
params = {"updated_since": watermark.start or "1970-01-01T00:00:00Z", "sort": "updated_at"}
for page in CursorPaginator(
    HttpClient(auth=auth), URL, items="data", next_cursor="next", params=params
).pages():
    new = watermark.new_items(page.items)  # drops what an earlier run already delivered
    sink.write(new)
    watermark.commit(new)  # saved only once the sink has them
```

```bash
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run mypy
```
