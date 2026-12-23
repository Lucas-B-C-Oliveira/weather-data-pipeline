"use server";

import { refresh, updateTag } from "next/cache";
import { cookies } from "next/headers";
import { z } from "zod";
import { api, type CollectionRun } from "@/lib/api/client";
import { collectionFailureMessage } from "@/lib/collection-error";
import { parseTemperatureUnit, parseWindSpeedUnit, UNIT_COOKIES } from "@/lib/units";
import { WEATHER_TAG } from "@/lib/weather";

const MAX_CITIES = 25;

const citiesSchema = z
  .array(z.string().trim().min(1).max(100))
  .max(MAX_CITIES, `Name up to ${MAX_CITIES} cities per collection.`);

export type CollectState =
  | { status: "idle" }
  | { status: "collected"; run: CollectionRun }
  | { status: "error"; message: string };

/**
 * Collects the current weather of the named cities (or of the 10 predefined ones when none is
 * named), then expires the cached readings, so the page re-renders with the new ones.
 */
export async function collectWeather(
  _previous: CollectState,
  formData: FormData,
): Promise<CollectState> {
  const cities = citiesSchema.safeParse(
    formData.getAll("city").filter((city) => typeof city === "string" && city.trim()),
  );
  if (!cities.success) {
    return { status: "error", message: cities.error.issues[0].message };
  }

  try {
    const { data, error } = await api.POST("/v1/collection-runs", {
      body: { cities: cities.data },
    });
    if (!data) {
      return {
        status: "error",
        message: error?.detail ?? "The Weather API rejected the request.",
      };
    }
    updateTag(WEATHER_TAG);
    return { status: "collected", run: data };
  } catch (error) {
    return { status: "error", message: collectionFailureMessage(error) };
  }
}

const YEAR_IN_SECONDS = 60 * 60 * 24 * 365;

/**
 * Remembers the units the reader picked, for temperature or for wind: whichever the submitted
 * button names. The page re-renders in them.
 */
export async function setUnits(formData: FormData): Promise<void> {
  const jar = await cookies();
  const options = {
    path: "/",
    maxAge: YEAR_IN_SECONDS,
    sameSite: "lax",
    // Only the server reads them: scripts in the page never need them. Not `secure`: a unit
    // preference is no secret, and Safari drops secure cookies on http://localhost.
    httpOnly: true,
  } as const;
  const temperature = formData.get(UNIT_COOKIES.temperature);
  if (typeof temperature === "string") {
    jar.set(UNIT_COOKIES.temperature, parseTemperatureUnit(temperature), options);
  }
  const windSpeed = formData.get(UNIT_COOKIES.windSpeed);
  if (typeof windSpeed === "string") {
    jar.set(UNIT_COOKIES.windSpeed, parseWindSpeedUnit(windSpeed), options);
  }
  refresh();
}
