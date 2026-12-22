import { describe, expect, it } from "vitest";
import { freshness, observedSpan, splitByAge } from "./freshness";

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

describe("splitByAge", () => {
  it("keeps stale readings out of what is compared", () => {
    const fresh = { city: "Lisbon", freshness: { status: "fresh" as const } };
    const ageing = { city: "Tokyo", freshness: { status: "ageing" as const } };
    const stale = { city: "Paris", freshness: { status: "stale" as const } };

    expect(splitByAge([fresh, stale, ageing])).toEqual({
      recent: [fresh, ageing],
      older: [stale],
    });
  });
});

describe("observedSpan", () => {
  it("finds the newest and oldest observation", () => {
    const readings = [
      { observed_at: "2026-12-22T17:15:00Z" },
      { observed_at: "2026-12-22T23:15:00Z" },
      { observed_at: "2026-12-22T21:00:00Z" },
    ];
    expect(observedSpan(readings)).toEqual({
      newest: "2026-12-22T23:15:00Z",
      oldest: "2026-12-22T17:15:00Z",
    });
  });
});
