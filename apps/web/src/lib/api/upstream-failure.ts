/**
 * The answer a route of this app gives when its call to the Weather API failed. The API's own
 * refusal (a 404, a 422 for a bad parameter, a 503, with `Retry-After` when it has one) passes
 * through with its status and RFC 9457 body, so the reader learns what actually went wrong. (The
 * routes using it read the CSV and the charts, which the API does not rate-limit: no 429.) Only when the API
 * gave no answer at all does this app answer 502 Bad Gateway itself (RFC 9110 §15.6.3).
 */
export function upstreamFailure(upstream: Response | null): Response {
  if (!upstream) {
    return new Response("The Weather API is not answering.", {
      status: 502,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }
  const headers = new Headers();
  for (const name of ["Content-Type", "Retry-After"]) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  return new Response(upstream.body, { status: upstream.status, headers });
}
