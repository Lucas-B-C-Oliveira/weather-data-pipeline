import "server-only";
import createClient from "openapi-fetch";
import { env } from "@/env";
import { resilientFetch } from "./resilient-fetch";
import type { components, paths } from "./schema";

/**
 * Typed client for the Weather API. Paths, parameters and bodies come from its OpenAPI document,
 * so a breaking change in the API fails the type check here instead of at runtime. Every call has a
 * timeout, and reads are retried on transient errors (see `resilient-fetch.ts`). Nothing is cached
 * here: `fetch` caches nothing unless asked, and reads are cached on purpose with `"use cache"` in
 * `lib/weather.ts` (node_modules/next/dist/docs/app/api-reference/functions/fetch.md).
 */
export const api = createClient<paths>({
  baseUrl: env.API_URL,
  fetch: resilientFetch,
});

export type RankedReading = components["schemas"]["RankedReading"];
export type CollectionRun = components["schemas"]["CollectionRun"];
export type Reading = components["schemas"]["Reading"];
export type Metric = components["schemas"]["Metric"];
export type Order = components["schemas"]["Order"];
export type Problem = components["schemas"]["Problem"];
