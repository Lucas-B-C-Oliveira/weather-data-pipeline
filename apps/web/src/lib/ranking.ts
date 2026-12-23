import { z } from "zod";
import type { Metric, Order, RankedReading } from "@/lib/api/client";
import { RECENT_MINUTES } from "@/lib/freshness";

type MetricView = {
  label: string;
  value: (reading: RankedReading) => number;
  unit: string;
  /** What each order means for this metric: "Warmest first", not "Highest first". */
  orders: Record<Order, string>;
};

export const METRICS: Record<Metric, MetricView> = {
  temperature: {
    label: "Temperature",
    value: (r) => r.temperature_celsius,
    unit: "°C",
    orders: { desc: "Warmest", asc: "Coldest" },
  },
  humidity: {
    label: "Humidity",
    value: (r) => r.humidity_percent,
    unit: "%",
    orders: { desc: "Most humid", asc: "Driest" },
  },
  wind_speed: {
    label: "Wind",
    value: (r) => r.wind_speed_mps,
    unit: "m/s",
    orders: { desc: "Windiest", asc: "Calmest" },
  },
};

const rankingSchema = z.object({
  sort: z.enum(["temperature", "humidity", "wind_speed"]).catch("temperature"),
  order: z.enum(["desc", "asc"]).catch("desc"),
  // Recent unless `?all=1` asks for every reading.
  recent: z
    .literal("1")
    .transform(() => false)
    .catch(true),
});

/** `recent`: only readings from the last 3 hours (the default, the summary's rule), so cities
 * collected hours apart are not ranked as if they were valid at the same time. `false` shows
 * every city's latest reading, each with its age. */
export type Ranking = { sort: Metric; order: Order; recent: boolean };

/** The ranking in the URL, falling back to "hottest first, last 3 hours" for anything unexpected. */
export function parseRanking(searchParams: Record<string, string | string[] | undefined>): Ranking {
  return rankingSchema.parse({
    sort: searchParams.sort,
    order: searchParams.order,
    recent: searchParams.all,
  });
}

/** The API's query for a ranking: `max_age_minutes` keeps only the recent readings. */
export function rankingQuery({ sort, order, recent }: Ranking) {
  return { sort_by: sort, order, ...(recent ? { max_age_minutes: RECENT_MINUTES } : {}) };
}

/** Cities in `?collected=` (ids, or lower-cased names), so the ranking can point them out. */
export function parseCollected(
  searchParams: Record<string, string | string[] | undefined>,
): Set<string> {
  const value = searchParams.collected;
  const names = (Array.isArray(value) ? value : [value ?? ""]).flatMap((v) => v.split(","));
  return new Set(names.map((name) => name.trim().toLowerCase()).filter(Boolean));
}

export function rankingHref({ sort, order, recent }: Ranking): string {
  return `/?${new URLSearchParams({ sort, order, ...(recent ? {} : { all: "1" }) })}`;
}

/** A city's page, by id: a name may belong to several cities. */
export function cityHref(cityId: string): `/cities/${string}` {
  return `/cities/${encodeURIComponent(cityId)}`;
}

/**
 * Bar length of each value, from 0 to 1, relative to the spread of the values shown. The smallest
 * value keeps a sliver so every city still has a visible bar.
 */
export function barLengths(values: number[]): number[] {
  const MIN_LENGTH = 0.06;
  const min = Math.min(...values, 0);
  const max = Math.max(...values);
  if (max === min) return values.map(() => 1);
  return values.map((value) => MIN_LENGTH + ((value - min) / (max - min)) * (1 - MIN_LENGTH));
}
