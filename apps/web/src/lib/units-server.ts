import "server-only";
import { cookies } from "next/headers";
import { parseTemperatureUnit, parseWindSpeedUnit, UNIT_COOKIES, type Units } from "@/lib/units";

/** The units this reader picked, from their cookies: the page renders in them from the first byte. */
export async function getUnits(): Promise<Units> {
  const jar = await cookies();
  return {
    temperature: parseTemperatureUnit(jar.get(UNIT_COOKIES.temperature)?.value),
    windSpeed: parseWindSpeedUnit(jar.get(UNIT_COOKIES.windSpeed)?.value),
  };
}
