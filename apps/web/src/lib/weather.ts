import "server-only";
import { connection } from "next/server";
import { api, type RankedReading, type Run } from "@/lib/api/client";
import { env } from "@/lib/env";
import type { Ranking } from "@/lib/ranking";

/** The API could not be reached or answered with an error. `error.tsx` shows it. */
export class ApiUnavailableError extends Error {
  constructor(cause?: unknown) {
    super(`The Weather API at ${env.API_URL} is not answering.`, { cause });
  }
}

async function request<T>(call: () => Promise<{ data?: T; error?: unknown }>): Promise<T> {
  // Weather changes between requests: never bake it into the prerendered page.
  await connection();
  try {
    const { data, error } = await call();
    if (data === undefined) throw new ApiUnavailableError(error);
    return data;
  } catch (error) {
    throw error instanceof ApiUnavailableError ? error : new ApiUnavailableError(error);
  }
}

export function getWeather({ sort, order }: Ranking): Promise<RankedReading[]> {
  return request(() => api.GET("/v1/weather", { params: { query: { sort_by: sort, order } } }));
}

export async function getRecentRuns(limit = 6): Promise<Run[]> {
  const page = await request(() => api.GET("/v1/runs", { params: { query: { limit } } }));
  return page.items;
}
