import type { RankedReading } from "@/lib/api/client";
import { formatNumber } from "@/lib/format";

/**
 * The unit system of the summary at the top of the page. The ranking always shows both: this only
 * picks which one the headline speaks in.
 */
export type UnitSystem = "metric" | "imperial";

export const UNIT_COOKIE = "units";

export const UNIT_SYSTEMS: Record<UnitSystem, { label: string; title: string }> = {
  metric: { label: "°C", title: "Celsius and metres per second" },
  imperial: { label: "°F", title: "Fahrenheit and miles per hour" },
};

export function parseUnitSystem(value: string | undefined): UnitSystem {
  return value === "imperial" ? "imperial" : "metric";
}

type Reading = Pick<
  RankedReading,
  "temperature_celsius" | "temperature_fahrenheit" | "wind_speed_mps" | "wind_speed_mph"
>;

/** "31.7 °C" or "89.1 °F", with a non-breaking space. */
export function formatTemperature(reading: Reading, units: UnitSystem): string {
  return units === "imperial"
    ? `${formatNumber(reading.temperature_fahrenheit)}\u00a0°F`
    : `${formatNumber(reading.temperature_celsius)}\u00a0°C`;
}

/** "6.4 m/s" or "14.3 mph". */
export function formatWind(reading: Reading, units: UnitSystem): string {
  return units === "imperial"
    ? `${formatNumber(reading.wind_speed_mph)}\u00a0mph`
    : `${formatNumber(reading.wind_speed_mps)}\u00a0m/s`;
}
