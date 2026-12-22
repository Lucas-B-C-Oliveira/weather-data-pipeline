import { expect, it } from "vitest";
import { thermalColor } from "./thermal";

it("uses the end colours beyond the scale", () => {
  expect(thermalColor(-40)).toBe(thermalColor(-10));
  expect(thermalColor(50)).toBe(thermalColor(35));
});

it("returns a stop's colour exactly", () => expect(thermalColor(25)).toBe("rgb(255 199 102)"));

it("interpolates between stops", () => expect(thermalColor(20)).toBe("rgb(212 215 142)"));
