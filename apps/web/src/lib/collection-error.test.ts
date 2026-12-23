import { describe, expect, it } from "vitest";
import { collectionFailureMessage } from "./collection-error";

describe("collectionFailureMessage", () => {
  it("does not call a slow collection an outage", () => {
    const timeout = new DOMException("The operation timed out.", "TimeoutError");
    expect(collectionFailureMessage(timeout)).toMatch(/taking longer than this page waits for/);
  });

  it("calls a refused connection an outage", () => {
    expect(collectionFailureMessage(new TypeError("fetch failed"))).toMatch(/not answering/);
  });
});
