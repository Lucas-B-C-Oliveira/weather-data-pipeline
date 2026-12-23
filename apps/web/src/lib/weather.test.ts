import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/cache", () => ({ cacheLife: () => {}, cacheTag: () => {} }));

const { request } = await import("./weather");

describe("request", () => {
  it("throws a plain Error, which survives a `use cache` boundary", async () => {
    const failure: Error = (await request<unknown>(async () => ({ error: { status: 503 } })).catch(
      (e: Error) => e,
    )) as Error;
    expect(failure.constructor).toBe(Error);
    expect(failure.message).toMatch(/answered with an error/);
  });

  it("calls an unreachable API not answering", async () => {
    const failure: Error = (await request<unknown>(async () => {
      throw new TypeError("fetch failed");
    }).catch((e: Error) => e)) as Error;
    expect(failure.constructor).toBe(Error);
    expect(failure.message).toMatch(/not answering/);
  });

  it("returns the data", async () => {
    await expect(request(async () => ({ data: [1] }))).resolves.toEqual([1]);
  });
});
