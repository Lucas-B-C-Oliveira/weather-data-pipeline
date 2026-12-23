import { describe, expect, it } from "vitest";
import { collectedPlaces, failureOf, fullName, splitDisplayName } from "./cities";

const MISSOURI = {
  id: "geonames:4409896",
  name: "Springfield",
  region: "Missouri",
  country: "United States",
  display_name: "Springfield",
};
const TOKYO = {
  id: "geonames:1850147",
  name: "Tokyo",
  display_name: "Tokyo",
  region: "Tokyo",
  country: "Japan",
};

describe("fullName", () => {
  it("reads like the API's name for a failed city", () => {
    expect(fullName(MISSOURI)).toBe("Springfield, Missouri, United States");
    expect(fullName({ name: "Xanadu" })).toBe("Xanadu");
  });

  it("skips a region that only repeats the name, and falls back to the country code", () => {
    expect(fullName(TOKYO)).toBe("Tokyo, Japan");
    expect(fullName({ name: "Asunción", region: "Asuncion", country: "Paraguay" })).toBe(
      "Asunción, Paraguay",
    );
    expect(fullName({ name: "Lisbon", country_code: "PT" })).toBe("Lisbon, PT");
  });
});

describe("a run's outcome per city", () => {
  const run = {
    resolutions: [
      { query: "Springfield", city: MISSOURI },
      { query: "Tokyo", city: TOKYO },
    ],
    failures: [{ city: "Springfield, Missouri, United States", reason: "Open-Meteo failed" }],
  };

  it("finds a failure named by the city's full name", () => {
    expect(failureOf(run, run.resolutions[0])).toBe("Open-Meteo failed");
    expect(failureOf(run, run.resolutions[1])).toBeUndefined();
  });

  it("lists only the places collected", () => {
    expect(collectedPlaces(run).map((place) => place.id)).toEqual([TOKYO.id]);
  });
});

describe("splitDisplayName", () => {
  it("keeps the name for the first line and the place for the second", () => {
    expect(
      splitDisplayName({
        city: "Springfield",
        display_name: "Springfield (Missouri, United States)",
      }),
    ).toEqual({ name: "Springfield", place: "Missouri, United States" });
  });
  it("has no place when the name alone identifies the city", () => {
    expect(splitDisplayName({ city: "Tokyo", display_name: "Tokyo" })).toEqual({
      name: "Tokyo",
      place: null,
    });
  });
  it("keeps a name with its own parentheses whole", () => {
    expect(splitDisplayName({ city: "Ciudad (Vieja)", display_name: "Ciudad (Vieja)" })).toEqual({
      name: "Ciudad (Vieja)",
      place: null,
    });
  });
});
