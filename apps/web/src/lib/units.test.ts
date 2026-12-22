import { describe, expect, it } from "vitest";
import {
  chartUnits,
  inProse,
  parseTemperatureUnit,
  parseWindSpeedUnit,
  temperatureParts,
  windParts,
} from "./units";

const reading = {
  temperature_celsius: 31.7,
  temperature_fahrenheit: 89.06,
  wind_speed_mps: 6.4,
  wind_speed_mph: 14.32,
};

describe("units", () => {
  it("shows both by default, and anything unknown as both", () => {
    expect(parseTemperatureUnit(undefined)).toBe("both");
    expect(parseTemperatureUnit("kelvin")).toBe("both");
    expect(parseTemperatureUnit("fahrenheit")).toBe("fahrenheit");
    expect(parseWindSpeedUnit("knots")).toBe("both");
    expect(parseWindSpeedUnit("mph")).toBe("mph");
  });

  it("gives the temperature in the unit asked for, or both", () => {
    expect(temperatureParts(reading, "celsius")).toEqual({ primary: "31.7\u00a0°C" });
    expect(temperatureParts(reading, "fahrenheit")).toEqual({ primary: "89.1\u00a0°F" });
    expect(temperatureParts(reading, "both")).toEqual({
      primary: "31.7\u00a0°C",
      secondary: "89.1\u00a0°F",
    });
  });

  it("gives the wind in the unit asked for, or both", () => {
    expect(windParts(reading, "mph")).toEqual({ primary: "14.3\u00a0mph" });
    expect(windParts(reading, "both").secondary).toBe("14.3\u00a0mph");
  });

  it("puts the second unit in brackets in a sentence", () => {
    expect(inProse(temperatureParts(reading, "both"))).toBe("31.7\u00a0°C (89.1\u00a0°F)");
    expect(inProse(temperatureParts(reading, "fahrenheit"))).toBe("89.1\u00a0°F");
  });

  it("draws a chart in one unit: the metric one when both are asked for", () => {
    expect(chartUnits({ temperature: "both", windSpeed: "mph" })).toEqual({
      temperature_unit: "celsius",
      wind_speed_unit: "mph",
    });
  });
});
