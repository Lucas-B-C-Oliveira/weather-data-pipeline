import { describe, expect, it } from "vitest";
import { upstreamFailure } from "./upstream-failure";

describe("upstreamFailure", () => {
  it("passes the API's refusal through: status, problem body and Retry-After", async () => {
    const problem = JSON.stringify({ status: 429, detail: "Try again in 12 s." });
    const answer = upstreamFailure(
      new Response(problem, {
        status: 429,
        headers: { "Content-Type": "application/problem+json", "Retry-After": "12" },
      }),
    );

    expect(answer.status).toBe(429);
    expect(answer.headers.get("Retry-After")).toBe("12");
    expect(answer.headers.get("Content-Type")).toBe("application/problem+json");
    expect(await answer.text()).toBe(problem);
  });

  it("keeps a 422 a 422, not a gateway error", () => {
    expect(upstreamFailure(new Response("{}", { status: 422 })).status).toBe(422);
  });

  it("answers 502 only when the API gave no answer", () => {
    expect(upstreamFailure(null).status).toBe(502);
  });
});
