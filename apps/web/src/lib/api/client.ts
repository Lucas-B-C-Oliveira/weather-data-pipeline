import "server-only";
import createClient from "openapi-fetch";
import { env } from "@/env";
import { resilientFetch } from "./resilient-fetch";
import type { components, paths } from "./schema";

/**
 * Typed client for the Weather API. Paths, parameters and bodies come from its OpenAPI document,
 * so a breaking change in the API fails the type check here instead of at runtime. Every call has a
 * timeout, and reads are retried on transient errors (see `resilient-fetch.ts`).
 */
export const api = createClient<paths>({
  baseUrl: env.API_URL,
  cache: "no-store",
  fetch: resilientFetch,
});

export type RankedReading = components["schemas"]["RankedReading"];
export type CollectionRun = components["schemas"]["CollectionRun"];
export type Reading = components["schemas"]["Reading"];
export type Metric = components["schemas"]["Metric"];
export type Order = components["schemas"]["Order"];
export type Problem = components["schemas"]["Problem"];
