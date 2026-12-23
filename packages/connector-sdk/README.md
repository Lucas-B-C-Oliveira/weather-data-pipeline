# connector-sdk

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

The reusable base of every connector. It knows HTTP, not any particular API: a connector adds the
URLs, parameters, response validation and the mapping to its project's models.

The Open-Meteo connector uses only the HTTP client (timeout, retries, rate limit, logs).
Pagination, sync state and OAuth are here for the next connectors, proven by tests against fake
APIs.

| What | How |
|---|---|
| Timeout | Two on every request, as requests takes them: `connect_timeout_seconds` to connect (3.05 s by default, requests' advice) and `timeout_seconds` for the answer once connected (10 s). Neither bounds the whole call, and a server sending a byte at a time resets the read timeout with each one: `deadline_seconds` (60 s by default) does: waiting for a slot and for the rate limiter (only while the deadline allows, the budget charged after), every attempt, an OAuth token request, the waits between attempts and reading the body. A watchdog shuts the request's socket down at the deadline, whatever the server drips (status line, headers, a body that never decodes; a TLS handshake is bounded by the socket timeout, cut to the time left), directly or through an HTTP(S)_PROXY; past it, `UpstreamUnavailableError` "gave no answer within N s". It does not cover DNS resolution: `getaddrinfo` runs before any socket exists, so a resolver that does not answer can make a call outlast its deadline by its own timeout (glibc: 5 s per try, 2 tries). Nor the connect phase across several IP addresses: each is tried with the full connect timeout, so a host whose addresses all hang can take that timeout once per address. A body is capped as it is decoded (`max_response_bytes`, 10 MiB): past it, `InvalidResponseError`, so a small gzip that decodes to gigabytes is refused, not held in memory |
| Retries | Network errors (any of them, a TLS failure included, even one that cannot recover such as a bad certificate), timeouts, 429, 500, 502, 503 and 504. Exponential backoff plus optional jitter (`jitter_seconds`), or the wait `Retry-After` asks for (up to `max_wait_seconds`). Only GET, which is safe to repeat; a read timeout too unless `retry_read_timeouts=False` (the server may still have the first request), and never a retry the deadline would cut short. A 429 still standing after that is a spent quota (`QuotaExhaustedError`, with `retry_after_seconds`) when it carried `Retry-After`; one without is retried, or, with `retry_429_without_retry_after=False`, a spent quota at once |
| Connections | A pool of `requests.Session`s, one lent per request and given back (requests promises no thread safety for a shared one, psf/requests#2766). The idle ones are capped: up to `pool_maxsize` (10), or the in-flight cap, are kept with their connection; without `max_concurrent_requests`, as many threads as call at once each borrow one. Threads that come and go leave none behind. Optionally `max_concurrent_requests` in flight at most. `close()`, or `with HttpClient(...) as client:`, releases them. Per-request `headers` (an API key, say) are never logged. Redirects are followed by the SDK, not requests, and only on the first URL's origin (at most 5; http upgraded to https allowed, as requests does): a redirect elsewhere, or down from https to http, is refused (`InvalidResponseError`), since requests would carry the call's own headers there. OAuth token requests never follow a redirect |
| Rate limit | Optional: `max_requests_per_second` spaces calls out; `call_budget` (`CallBudget` of `Quota`s, per minute, hour, day...) refuses a call before it is sent once it would not fit in a quota. A call can weigh more than one (`get_json(..., weight=2.5)`), for APIs that count a big request as several calls. Both count every attempt, retries and the repeat after a 401 included. In the process's memory |
| Logs | One line per attempt that ends in an answer or a network error: method, URL (secret parameters masked, credentials dropped), status or error (a DNS failure said as such), duration, attempt number, wait before the next. An attempt cut by the deadline, a body over `max_response_bytes` or a refused redirect raises its typed error with no line of its own. OAuth's token requests get a line of their own, failed or not |
| Errors | Typed: `UpstreamUnavailableError` (unreachable, 429 or 5xx; the transient ones retried first), `QuotaExhaustedError` (the budget is spent, nothing sent; the API's 429 above; or any answer a connector's `quota_spent` hook calls a spent quota), `UpstreamRejectedError` (4xx other than 429), `InvalidRequestError` (a URL no request can go to, nothing sent), `InvalidResponseError` (broken contract). Their text is safe to show anyone: at most host and path, the status, a few words; never the query or credentials. Of the API's answer, only the reason a connector's `error_reason` reads from it (hooks get a `FailedResponse`: status, headers, text, `json()`), when it is at most 120 characters on one line and quotes nothing the request sent, query or headers. `status` and `body_excerpt` (the answer's first 200 characters) keep the rest for logs |
| Authentication | Any `requests` auth (API key, bearer...), when a connector needs it |
| OAuth 2.0 | `ClientCredentialsAuth`, `RefreshTokenAuth`: the token is reused until shortly before it expires (or for half its life, if it is short-lived), only if it is a Bearer token (RFC 6749 §7.1). After a 401, a new token and one more attempt, counted and logged like any other. Client id and secret form-urlencoded into HTTP Basic (§2.3.1). Rotated refresh tokens kept. A token answer is capped at 64 KiB decoded (`max_response_bytes`) and read within the calling request's deadline. Token requests are not counted by the limits above: they go to the authorization server. Secrets never logged |
| Pagination | `CursorPaginator`, `OffsetPaginator`, `PageNumberPaginator`, `LinkHeaderPaginator` (RFC 8288): a page is requested only when iteration reaches it. Yields items, or pages with `next` and a `checkpoint` to resume from. A cursor or `next` link back to a page already read, or the same full page twice by offset or number, raises instead of looping; with a total, a short page midway is not taken for the end. `max_pages` bounds a run, its last page saying where to go on. A `Link` to another host (scheme, host or port; http upgraded to https aside, as requests allows) is refused, since the client's credentials would go with it; with `allow_other_hosts=True` it is followed without them (`get_json(..., authenticated=False)`) |
| Incremental sync | `StateStore`: one checkpoint per stream; `JsonFileStateStore` saves atomically, one thread at a time (one writer process). Save it only after the sink has the items (as Singer and dlt do): a failure repeats work, never loses it. A page's `checkpoint` survives the end of a run: the next one asks only for what came after, re-reading at most the last page. `Watermark` keeps the highest `updated_at` (or any growing field: text or a finite number, never NaN) handed off, asks from it inclusively and drops what it already delivered at that value, by key. Caveats: resuming from an offset or page number can skip or repeat items if the list changed; a watermark never skips one only if the API filters inclusively and sorts ascending (checked: out of order raises), and with offset paging items that change mid-run can still shift past it |

## Known limitations

Each one is reproduced against the code as it is; none affects the weather app, which uses only the HTTP client.

- A failure at the OAuth token endpoint (a 503, a dropped connection) is not retried: the call fails at once.
- An exception raised by `on_refresh_token` (saving the rotated token) escapes as it is, not as a `ConnectorError`.
- `Watermark` compares values as text when they are text: timestamps must all come in one format (`…:00Z` and `…:00.500Z` misorder).
- `OffsetPaginator` and `PageNumberPaginator` stop at the first short page when the API gives no total: a server that caps the page size below `limit` ends the listing after one page.
- Two consecutive full pages with identical content are taken for an API that ignores the offset or page number, and raise.
- `rel` in a `Link` header is compared case-sensitively: `rel="Next"` is not followed, although RFC 8288 makes it case-insensitive.
- Secret query parameters are masked in logs by a fixed list of names (`key`, `token`, `api_key`…): a secret under another name is logged.
- 408, 522 and 524 are not retried: they fail at once.
- A `Retry-After` date in the obsolete asctime format is read in the machine's local time zone.
- The weather app uses only the HTTP client. OAuth, pagination and incremental sync are capabilities of the SDK, covered by its own tests against fake APIs, not used by the app.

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
