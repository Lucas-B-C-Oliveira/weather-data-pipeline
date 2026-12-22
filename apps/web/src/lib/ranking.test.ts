import { describe, expect, it } from "vitest";
import { barLengths, parseRanking, rankingHref } from "./ranking";

describe("parseRanking", () => {
  it("reads the ranking from the URL", () => {
    expect(parseRanking({ sort: "humidity", order: "asc" })).toEqual({
      sort: "humidity",
      order: "asc",
    });
  });
  it("falls back to hottest first", () => {
    expect(parseRanking({ sort: "pressure", order: ["asc", "desc"] })).toEqual({
      sort: "temperature",
      order: "desc",
    });
  });
});

it("builds the URL of a ranking", () => {
  expect(rankingHref({ sort: "wind_speed", order: "desc" })).toBe("/?sort=wind_speed&order=desc");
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
