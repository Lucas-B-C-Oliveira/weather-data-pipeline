import { z } from "zod";
import type { Metric, Order, RankedReading } from "@/lib/api/client";

type MetricView = {
  label: string;
  value: (reading: RankedReading) => number;
  unit: string;
};

export const METRICS: Record<Metric, MetricView> = {
  temperature: {
    label: "Temperature",
    value: (r) => r.temperature_celsius,
    unit: "°C",
  },
  humidity: {
    label: "Humidity",
    value: (r) => r.humidity_percent,
    unit: "%",
  },
  wind_speed: {
    label: "Wind",
    value: (r) => r.wind_speed_mps,
    unit: "m/s",
  },
};

const rankingSchema = z.object({
  sort: z.enum(["temperature", "humidity", "wind_speed"]).catch("temperature"),
  order: z.enum(["desc", "asc"]).catch("desc"),
});

export type Ranking = { sort: Metric; order: Order };

/** The ranking in the URL, falling back to "hottest first" for anything unexpected. */
export function parseRanking(searchParams: Record<string, string | string[] | undefined>): Ranking {
  return rankingSchema.parse({
    sort: searchParams.sort,
    order: searchParams.order,
  });
}

export function rankingHref({ sort, order }: Ranking): string {
  return `/?${new URLSearchParams({ sort, order })}`;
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
