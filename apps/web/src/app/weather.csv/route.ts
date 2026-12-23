import type { NextRequest } from "next/server";
import { env } from "@/env";
import { resilientFetch } from "@/lib/api/resilient-fetch";
import { upstreamFailure } from "@/lib/api/upstream-failure";

/**
 * The weather CSV, served from this origin. It forwards the ranking parameters to the API, so
 * the file matches the ranking on screen.
 */
export async function GET(request: NextRequest) {
  const url = new URL("/v1/weather.csv", env.API_URL);
  // Only the parameters the page sets are passed on; the API validates their values.
  for (const name of [
    "sort_by",
    "order",
    "temperature_unit",
    "wind_speed_unit",
    "max_age_minutes",
  ]) {
    const value = request.nextUrl.searchParams.get(name);
    if (value) url.searchParams.set(name, value);
  }

  const upstream = await resilientFetch(url, { cache: "no-store" }).catch(() => null);
  if (!upstream?.ok) return upstreamFailure(upstream);
  // The API names the file (see packages/file-naming); pass its name through unchanged.
  return new Response(upstream.body, {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": upstream.headers.get("Content-Disposition") ?? "attachment",
    },
  });
}
