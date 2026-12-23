/**
 * `fetch` for calls to the Weather API: the same discipline the connector SDK applies to Open-Meteo.
 *
 * - Every call has a timeout, so a hung API shows an error instead of a page that never loads.
 * - Reads (GET, HEAD) are retried up to twice, with exponential backoff, on what can recover: a
 *   network error (the API restarting) and 429, 502, 503, 504, honouring a `Retry-After` of up to
 *   5 s. A 500 is not retried: from our own API it is a bug, and asking again repeats it.
 * - Writes are never retried: a second `POST /v1/collection-runs` would collect twice.
 * - A timeout is not retried either: the API answered nothing in time, and waiting again only
 *   makes the page slower. Nor is a request its caller cancelled.
 */

type Fetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

export interface ResilientFetchOptions {
  fetch?: Fetch;
  sleep?: (ms: number) => Promise<void>;
  readTimeoutMs?: number;
  /**
   * A collection waits on Open-Meteo. A usual one takes seconds, and the API bounds it at 55 s
   * end to end (a few seconds normally). If this wait ever ends first, the
   * API still finishes and records it: the caller only stops waiting.
   */
  writeTimeoutMs?: number;
  maxRetries?: number;
  baseDelayMs?: number;
  /** A longer `Retry-After` is not waited for: the caller gets the 429 and its message. */
  maxRetryAfterMs?: number;
}

const RETRYABLE_STATUSES = new Set([429, 502, 503, 504]);

export function createResilientFetch({
  fetch: send = globalThis.fetch,
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  readTimeoutMs = 10_000,
  writeTimeoutMs = 60_000,
  maxRetries = 2,
  baseDelayMs = 300,
  maxRetryAfterMs = 5_000,
}: ResilientFetchOptions = {}): Fetch {
  return async (input, init) => {
    const request = new Request(input, init);
    const isRead = request.method === "GET" || request.method === "HEAD";
    const timeoutMs = isRead ? readTimeoutMs : writeTimeoutMs;

    for (let attempt = 0; ; attempt++) {
      const mayRetry = isRead && attempt < maxRetries;
      const backoffMs = baseDelayMs * 2 ** attempt;
      const signal = AbortSignal.any([request.signal, AbortSignal.timeout(timeoutMs)]);

      let response: Response;
      try {
        response = await send(request.clone(), { signal });
      } catch (error) {
        if (!mayRetry || isTimeout(error) || request.signal.aborted) throw error;
        await sleep(backoffMs);
        continue;
      }

      if (!mayRetry || !RETRYABLE_STATUSES.has(response.status)) return response;
      const waitMs = retryAfterMs(response) ?? backoffMs;
      if (waitMs > maxRetryAfterMs) return response;
      await response.body?.cancel();
      await sleep(waitMs);
    }
  };
}

function isTimeout(error: unknown): boolean {
  return error instanceof DOMException && error.name === "TimeoutError";
}

/** `Retry-After` as seconds or as an HTTP date; `undefined` when absent or unreadable. */
function retryAfterMs(response: Response): number | undefined {
  const header = response.headers.get("Retry-After");
  if (!header) return undefined;
  const seconds = Number(header);
  if (Number.isFinite(seconds)) return Math.max(0, seconds * 1000);
  const date = Date.parse(header);
  return Number.isNaN(date) ? undefined : Math.max(0, date - Date.now());
}

export const resilientFetch = createResilientFetch();
