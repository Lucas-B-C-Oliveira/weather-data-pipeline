/**
 * What the reader is told when a collection request got no answer. A timeout is not an outage:
 * a request the API received keeps collecting after the page stops waiting, and the run is
 * recorded when it is stored (not if the API is stopped before that).
 */
export function collectionFailureMessage(error: unknown): string {
  if (error instanceof DOMException && error.name === "TimeoutError") {
    return "The collection is taking longer than this page waits for. If the API received it, it goes on there and appears under Collections once stored; if it never appears, collect again.";
  }
  return "The Weather API is not answering. Is it running?";
}
