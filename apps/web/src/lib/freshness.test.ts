import { describe, expect, it } from "vitest";
import { freshness } from "./freshness";

const OBSERVED = "2026-12-22T15:15:00Z";
const after = (minutes: number) => Date.parse(OBSERVED) + minutes * 60_000;

describe("freshness", () => {
  it("is fresh for two Open-Meteo refreshes", () => {
    expect(freshness(OBSERVED, after(0))).toBe("fresh");
    expect(freshness(OBSERVED, after(30))).toBe("fresh");
  });

  it("is ageing for a few hours", () => {
    expect(freshness(OBSERVED, after(31))).toBe("ageing");
    expect(freshness(OBSERVED, after(180))).toBe("ageing");
  });

  it("is stale after that", () => {
    expect(freshness(OBSERVED, after(181))).toBe("stale");
  });
});
