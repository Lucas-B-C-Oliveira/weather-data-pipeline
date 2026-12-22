import { describe, expect, it } from "vitest";
import { formatTemperature, formatWind, parseUnitSystem } from "./units";

const reading = {
  temperature_celsius: 31.7,
  temperature_fahrenheit: 89.06,
  wind_speed_mps: 6.4,
  wind_speed_mph: 14.32,
};

describe("units", () => {
  it("speaks metric by default", () => {
    expect(parseUnitSystem(undefined)).toBe("metric");
    expect(parseUnitSystem("kelvin")).toBe("metric");
    expect(parseUnitSystem("imperial")).toBe("imperial");
  });

  it("formats the temperature in the chosen unit", () => {
    expect(formatTemperature(reading, "metric")).toBe("31.7\u00a0°C");
    expect(formatTemperature(reading, "imperial")).toBe("89.1\u00a0°F");
  });

  it("formats the wind in the chosen unit", () => {
    expect(formatWind(reading, "metric")).toBe("6.4\u00a0m/s");
    expect(formatWind(reading, "imperial")).toBe("14.3\u00a0mph");
  });
});
