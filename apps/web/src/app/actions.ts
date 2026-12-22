"use server";

import { refresh, updateTag } from "next/cache";
import { cookies } from "next/headers";
import { z } from "zod";
import { api, type Run } from "@/lib/api/client";
import { parseUnitSystem, UNIT_COOKIE } from "@/lib/units";
import { WEATHER_TAG } from "@/lib/weather";

const MAX_CITIES = 25;

const citiesSchema = z
  .array(z.string().trim().min(1).max(100))
  .max(MAX_CITIES, `Name up to ${MAX_CITIES} cities per collection.`);

export type CollectState =
  | { status: "idle" }
  | { status: "collected"; run: Run }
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
    const { data, error } = await api.POST("/v1/runs", {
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
  } catch {
    return {
      status: "error",
      message: "The Weather API is not answering. Is it running?",
    };
  }
}

const YEAR_IN_SECONDS = 60 * 60 * 24 * 365;

/** Remembers which units the summary speaks in (°C and m/s, or °F and mph). */
export async function setUnits(formData: FormData): Promise<void> {
  const units = parseUnitSystem(formData.get("units")?.toString());
  (await cookies()).set(UNIT_COOKIE, units, {
    path: "/",
    maxAge: YEAR_IN_SECONDS,
    sameSite: "lax",
    // Only the server reads it: scripts in the page never need it.
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
  });
  refresh();
}
