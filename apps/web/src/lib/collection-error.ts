/**
 * What the reader is told when a collection request got no answer. A timeout is not an outage:
 * the API keeps collecting after the page stops waiting, and records the run when it is done.
 */
export function collectionFailureMessage(error: unknown): string {
  if (error instanceof DOMException && error.name === "TimeoutError") {
    return "The collection is taking longer than usual. It goes on in the API and will appear under Collections when it ends.";
  }
  return "The Weather API is not answering. Is it running?";
}
