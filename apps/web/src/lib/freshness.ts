/**
 * How current a reading is. Open-Meteo's current weather is a weather model's value for a 15-minute
 * step (the latest at or before the request, as observed), and the models run again every 1 to 6 hours. A reading is fresh
 * for two such intervals, ageing up to 3 hours (this project's choice, halfway through the slowest
 * model's cycle), then stale: worth collecting again. The same limits as the API's `freshness`
 * (apps/api/src/weather/process/freshness.py); the badge recomputes it in the browser so it stays
 * right while the page is open.
 */
export type Freshness = "fresh" | "ageing" | "stale";

const MINUTE = 60_000;
const DAY = 24 * 60 * MINUTE;
const FRESH_FOR = 30 * MINUTE;
const AGEING_FOR = 3 * 60 * MINUTE;

/** Readings younger than this are "recent": the summary and the "Last 3 hours" ranking use them. */
export const RECENT_MINUTES = AGEING_FOR / MINUTE;

export const FRESHNESS_LABELS: Record<Freshness, string> = {
  fresh: "Fresh",
  ageing: "Ageing",
  stale: "Stale: collect again",
};

/** A time further ahead of the clock than this is not believed (the API's MAX_CLOCK_SKEW). */
const CLOCK_SKEW = 30 * MINUTE;

export function freshness(observedAt: string, now: number): Freshness {
  const age = now - Date.parse(observedAt);
  if (age < -CLOCK_SKEW) return "stale";
  if (age <= FRESH_FOR) return "fresh";
  if (age <= AGEING_FOR) return "ageing";
  return "stale";
}

/**
 * A city's latest believable reading: the newest not stamped beyond the clock skew ahead of `now`,
 * as the API judges it; such a reading stays in the history, flagged, but is never the latest.
 */
export function latestReading<R extends { observed_at: string }>(newestFirst: R[], now: number): R {
  return newestFirst.find((r) => Date.parse(r.observed_at) - now <= CLOCK_SKEW) ?? newestFirst[0];
}

/**
 * The readings of the 24 hours up to `latest`, newest first: none after it, so a reading stamped
 * in the future never stretches the day (the API's history still lists it, flagged).
 */
export function dayTo<R extends { observed_at: string }>(latest: R, newestFirst: R[]): R[] {
  const end = Date.parse(latest.observed_at);
  return newestFirst.filter((r) => {
    const time = Date.parse(r.observed_at);
    return time <= end && time >= end - DAY;
  });
}

/** Readings from the last 3 hours, which can be compared, and the older ones, which cannot.
 * Judged at `now`, when the page renders: the API's own verdict may come from a cached answer. */
export function splitByAge<R extends { observed_at: string }>(
  readings: R[],
  now: number,
): { recent: R[]; older: R[] } {
  const stale = (r: R) => freshness(r.observed_at, now) === "stale";
  return {
    recent: readings.filter((r) => !stale(r)),
    older: readings.filter(stale),
  };
}

/** The newest and oldest valid times among the readings. */
export function observedSpan(readings: { observed_at: string }[]): {
  newest: string;
  oldest: string;
} {
  const times = readings.map((r) => r.observed_at).sort();
  return { newest: times[times.length - 1], oldest: times[0] };
}
