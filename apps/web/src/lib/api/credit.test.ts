import { describe, expect, it } from "vitest";
import { withCredit } from "./credit";

describe("withCredit", () => {
  it("keeps the API's licence link on a file served on its behalf", () => {
    const link = '<https://creativecommons.org/licenses/by/4.0/>; rel="license"';
    const headers = withCredit(new Response("", { headers: { Link: link } }), {
      "Content-Type": "text/csv",
    });
    expect(headers.get("Link")).toBe(link);
    expect(headers.get("Content-Type")).toBe("text/csv");
  });
});
