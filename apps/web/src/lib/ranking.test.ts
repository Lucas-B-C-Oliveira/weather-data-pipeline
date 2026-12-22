import { describe, expect, it } from "vitest";
import { barLengths, parseRanking, rankingHref, rankingQuery } from "./ranking";

describe("parseRanking", () => {
  it("reads the ranking from the URL", () => {
    expect(parseRanking({ sort: "humidity", order: "asc", recent: "1" })).toEqual({
      sort: "humidity",
      order: "asc",
      recent: true,
    });
  });
  it("falls back to hottest first, every reading", () => {
    expect(parseRanking({ sort: "pressure", order: ["asc", "desc"], recent: "yes" })).toEqual({
      sort: "temperature",
      order: "desc",
      recent: false,
    });
  });
});

it("builds the URL of a ranking", () => {
  expect(rankingHref({ sort: "wind_speed", order: "desc", recent: false })).toBe(
    "/?sort=wind_speed&order=desc",
  );
  expect(rankingHref({ sort: "humidity", order: "asc", recent: true })).toBe(
    "/?sort=humidity&order=asc&recent=1",
  );
});

it("asks the API for recent readings only when the ranking is recent", () => {
  expect(rankingQuery({ sort: "temperature", order: "desc", recent: false })).toEqual({
    sort_by: "temperature",
    order: "desc",
  });
  expect(rankingQuery({ sort: "temperature", order: "desc", recent: true })).toEqual({
    sort_by: "temperature",
    order: "desc",
    max_age_minutes: 180,
  });
});

describe("barLengths", () => {
  it("is proportional for positive values", () => {
    const [full, half] = barLengths([10, 5]);
    expect(full).toBe(1);
    expect(half).toBeCloseTo(0.53);
  });
  it("spans negative values", () => expect(barLengths([-10, 10])).toEqual([0.06, 1]));
  it("fills every bar when all values are equal", () => expect(barLengths([0, 0])).toEqual([1, 1]));
});
