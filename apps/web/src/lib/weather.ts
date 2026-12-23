import "server-only";
import { cacheLife, cacheTag } from "next/cache";
import { env } from "@/env";
import { api, type CollectionRun, type RankedReading, type Reading } from "@/lib/api/client";
import { type Ranking, rankingQuery } from "@/lib/ranking";

/**
 * The pages' reads of the Weather API (ranking, collections, a city's readings) are cached on this
 * server (`"use cache"`), under one tag. Not cached: the chart image and the CSV download
 * (`app/charts/[file]/route.ts`, `app/weather.csv/route.ts`), fetched from the API on every
 * request, and the check `proxy.ts` makes before a city page (it remembers a city found with
 * readings for a minute).
 *
 * - A collection made from this app expires the tag at once (`updateTag` in `app/actions.ts`), so
 *   the page shows the new readings straight away.
 * - A collection made elsewhere (curl, the API reference) is not announced: once a cached answer
 *   is a minute old, the next visit still sees it and refreshes it in the background, and the
 *   visit after that sees the new readings. An answer 10 minutes old is never shown.
 *
 * Weather only changes when someone collects, so most page views read the API only through this
 * cache; the chart image each ranking shows is still drawn by the API on every view.
 *
 * Callers render at request time (`await connection()`): the API is not there while the app is
 * built, so nothing may be fetched during prerendering.
 */
export const WEATHER_TAG = "weather";

const WEATHER_CACHE = { stale: 30, revalidate: 60, expire: 600 };

/**
 * Reads the API, or throws: `error.tsx` shows the failure. A plain `Error`, never a class of our
 * own: an error thrown inside `"use cache"` reaches the caller rebuilt, without its class or extra
 * properties (node_modules/next/dist/docs/app/api-reference/directives/use-cache.md, "Thrown
 * errors"). A failure is thrown rather than returned, so the default (in-memory) cache handler
 * stores nothing for it: the next request, or "Try again", asks the API afresh. A custom
 * `cacheHandlers` could behave otherwise; this app sets none.
 */
export async function request<T>(call: () => Promise<{ data?: T; error?: unknown }>): Promise<T> {
  let answer: { data?: T; error?: unknown };
  try {
    answer = await call();
  } catch (cause) {
    throw new Error(`The Weather API at ${env.API_URL} is not answering.`, { cause });
  }
  if (answer.data === undefined) {
    throw new Error(`The Weather API at ${env.API_URL} answered with an error.`, {
      cause: answer.error,
    });
  }
  return answer.data;
}

export async function getWeather(ranking: Ranking): Promise<RankedReading[]> {
  "use cache";
  cacheTag(WEATHER_TAG);
  cacheLife(WEATHER_CACHE);
  return request(() => api.GET("/v1/weather", { params: { query: rankingQuery(ranking) } }));
}

export async function getRecentCollectionRuns(limit = 6): Promise<CollectionRun[]> {
  "use cache";
  cacheTag(WEATHER_TAG);
  cacheLife(WEATHER_CACHE);
  const page = await request(() =>
    api.GET("/v1/collection-runs", { params: { query: { limit } } }),
  );
  return page.items;
}

/** The newest 96 readings of one city, newest first: a day of 15-minute windows if it was
 * collected that often, more than a day if it was collected less often (the city page keeps the
 * 24 hours before its latest), less if some are stamped in the future. By id: a name may belong
 * to several cities. */
export async function getCityHistory(cityId: string): Promise<Reading[]> {
  "use cache";
  cacheTag(WEATHER_TAG);
  cacheLife(WEATHER_CACHE);
  const ONE_DAY_OF_WINDOWS = 96;
  const page = await request(() =>
    api.GET("/v1/readings", {
      params: { query: { city_id: [cityId], limit: ONE_DAY_OF_WINDOWS } },
    }),
  );
  return page.items;
}

/** The ids of the known cities with this name (any case): one, several namesakes, or none. */
export async function getCityIdsNamed(name: string): Promise<string[]> {
  "use cache";
  cacheTag(WEATHER_TAG);
  cacheLife(WEATHER_CACHE);
  const cities = await request(() => api.GET("/v1/cities"));
  return cities.filter((c) => c.name.toLowerCase() === name.toLowerCase()).map((c) => c.id);
}
