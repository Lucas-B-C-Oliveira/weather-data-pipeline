import { describe, expect, it } from "vitest";
import { routeCity } from "./city-route";

const CITIES = [
  { id: "geonames:2267057", name: "Lisbon" },
  { id: "geonames:4250542", name: "Springfield" },
  { id: "geonames:4409896", name: "Springfield" },
];

describe("routeCity", () => {
  it("knows a city by its id", () => {
    expect(routeCity("geonames:2267057", CITIES)).toEqual({ kind: "known" });
  });

  it("leads an old link by name to the one city of that name", () => {
    expect(routeCity("lisbon", CITIES)).toEqual({ kind: "renamed", id: "geonames:2267057" });
  });

  it("does not guess between namesakes, nor accept an id it does not know", () => {
    expect(routeCity("Springfield", CITIES)).toEqual({ kind: "unknown" });
    expect(routeCity("geonames:1", CITIES)).toEqual({ kind: "unknown" });
    expect(routeCity("Atlantis", CITIES)).toEqual({ kind: "unknown" });
  });
});
