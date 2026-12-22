import { describe, expect, it } from "vitest";
import { flag, formatDuration, formatNumber, formatUtcTime, timeAgo } from "./format";

describe("formatNumber", () => {
  it("uses a true minus sign", () => expect(formatNumber(-8.14)).toBe("\u22128.1"));
  it("never prints a negative zero", () => expect(formatNumber(-0.04)).toBe("0.0"));
  it("takes the number of decimals", () => expect(formatNumber(71.6, 0)).toBe("72"));
});

describe("flag", () => {
  it("turns a country code into its flag", () => expect(flag("br")).toBe("🇧🇷"));
  it("ignores a missing or malformed code", () => {
    expect(flag(null)).toBe("");
    expect(flag("BRA")).toBe("");
  });
});

describe("timeAgo", () => {
  const now = Date.parse("2026-12-22T12:00:00Z");
  it("says just now under a minute", () =>
    expect(timeAgo("2026-12-22T11:59:30Z", now)).toBe("just now"));
  it("counts minutes", () => expect(timeAgo("2026-12-22T11:48:00Z", now)).toBe("12 minutes ago"));
  it("counts days", () => expect(timeAgo("2026-12-21T12:00:00Z", now)).toBe("yesterday"));
});

it("formats times in UTC", () => expect(formatUtcTime("2026-12-22T14:05:00Z")).toBe("14:05 UTC"));

it("formats durations", () => {
  expect(formatDuration(412)).toBe("412 ms");
  expect(formatDuration(1340)).toBe("1.3 s");
});
