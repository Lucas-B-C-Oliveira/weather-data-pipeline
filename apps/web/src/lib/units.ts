import type { RankedReading } from "@/lib/api/client";
import { formatNumber } from "@/lib/format";

/**
 * Which units the page shows, picked by the reader: one choice for temperature, one for wind,
 * each one unit or both. Named as the API and Open-Meteo name them.
 */
export type TemperatureUnit = "celsius" | "fahrenheit" | "both";
export type WindSpeedUnit = "ms" | "mph" | "both";
export type Units = { temperature: TemperatureUnit; windSpeed: WindSpeedUnit };

export const DEFAULT_UNITS: Units = { temperature: "both", windSpeed: "both" };

export const UNIT_COOKIES = { temperature: "temperature_unit", windSpeed: "wind_speed_unit" };

export const TEMPERATURE_UNITS: Record<TemperatureUnit, string> = {
  celsius: "°C",
  fahrenheit: "°F",
  both: "Both",
};

export const WIND_SPEED_UNITS: Record<WindSpeedUnit, string> = {
  ms: "m/s",
  mph: "mph",
  both: "Both",
};

export function parseTemperatureUnit(value: string | undefined): TemperatureUnit {
  return value === "celsius" || value === "fahrenheit" ? value : "both";
}

export function parseWindSpeedUnit(value: string | undefined): WindSpeedUnit {
  return value === "ms" || value === "mph" ? value : "both";
}

type Reading = Pick<
  RankedReading,
  "temperature_celsius" | "temperature_fahrenheit" | "wind_speed_mps" | "wind_speed_mph"
>;

/** A value in the main unit asked for, and the other one when both are asked for. */
export type Parts = { primary: string; secondary?: string };

export function temperatureParts(reading: Reading, unit: TemperatureUnit): Parts {
  const celsius = `${formatNumber(reading.temperature_celsius)}\u00a0°C`;
  const fahrenheit = `${formatNumber(reading.temperature_fahrenheit)}\u00a0°F`;
  if (unit === "fahrenheit") return { primary: fahrenheit };
  return unit === "both" ? { primary: celsius, secondary: fahrenheit } : { primary: celsius };
}

export function windParts(reading: Reading, unit: WindSpeedUnit): Parts {
  const ms = `${formatNumber(reading.wind_speed_mps)}\u00a0m/s`;
  const mph = `${formatNumber(reading.wind_speed_mph)}\u00a0mph`;
  if (unit === "mph") return { primary: mph };
  return unit === "both" ? { primary: ms, secondary: mph } : { primary: ms };
}

/** For a sentence: "31.7 °C (89.1 °F)" when both are asked for. */
export function inProse({ primary, secondary }: Parts): string {
  return secondary ? `${primary} (${secondary})` : primary;
}

/** A chart bar holds one value: `both` draws the metric unit. */
export function chartUnits(units: Units): { temperature_unit: string; wind_speed_unit: string } {
  return {
    temperature_unit: units.temperature === "fahrenheit" ? "fahrenheit" : "celsius",
    wind_speed_unit: units.windSpeed === "mph" ? "mph" : "ms",
  };
}
