import "server-only";
import createClient from "openapi-fetch";
import { env } from "@/lib/env";
import type { components, paths } from "./schema";

/**
 * Typed client for the Weather API. Paths, parameters and bodies come from its OpenAPI document,
 * so a breaking change in the API fails the type check here instead of at runtime.
 */
export const api = createClient<paths>({
  baseUrl: env.API_URL,
  cache: "no-store",
});

export type RankedReading = components["schemas"]["RankedReading"];
export type Run = components["schemas"]["Run"];
export type Metric = components["schemas"]["Metric"];
export type Order = components["schemas"]["Order"];
export type Problem = components["schemas"]["Problem"];
