"use server";

import { refresh } from "next/cache";
import { z } from "zod";
import { api, type Run } from "@/lib/api/client";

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
 * named), then re-renders the page with the new readings.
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
    refresh();
    return { status: "collected", run: data };
  } catch {
    return {
      status: "error",
      message: "The Weather API is not answering. Is it running?",
    };
  }
}
