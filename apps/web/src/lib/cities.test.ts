import { describe, expect, it } from "vitest";
import { fullName, placeName, qualifier } from "./cities";

const MISSOURI = { name: "Springfield", region: "Missouri", country: "United States" };
const TOKYO = { name: "Tokyo", region: "Tokyo", country: "Japan" };

describe("qualifier", () => {
  it("names the region and the country", () => {
    expect(qualifier(MISSOURI)).toBe("Missouri, United States");
  });

  it("skips a region that only repeats the name, and falls back to the country code", () => {
    expect(qualifier(TOKYO)).toBe("Japan");
    expect(qualifier({ name: "Asunción", region: "Asuncion", country: "Paraguay" })).toBe(
      "Paraguay",
    );
    expect(qualifier({ name: "Lisbon", country_code: "PT" })).toBe("PT");
  });
});

describe("fullName", () => {
  it("reads like the API's name for a failed city", () => {
    expect(fullName(MISSOURI)).toBe("Springfield, Missouri, United States");
    expect(fullName({ name: "Xanadu" })).toBe("Xanadu");
  });
});

describe("placeName", () => {
  it("always says where the city is", () => {
    expect(placeName(MISSOURI)).toBe("Springfield (Missouri, United States)");
    expect(placeName(TOKYO)).toBe("Tokyo (Japan)");
  });
});
