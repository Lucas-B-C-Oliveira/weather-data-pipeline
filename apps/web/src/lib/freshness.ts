/**
 * How current a reading is. Open-Meteo's current weather is a weather model's value, valid at the
 * start of a 15-minute interval, and the models run again every 1 to 6 hours. A reading is fresh
 * for two such intervals, ageing up to 3 hours (this project's choice, halfway through the slowest
 * model's cycle), then stale: worth collecting again. The same limits as the API's `freshness`
 * (apps/api/src/weather/process/freshness.py); the badge recomputes it in the browser so it stays
 * right while the page is open.
 */
export type Freshness = "fresh" | "ageing" | "stale";

const MINUTE = 60_000;
const FRESH_FOR = 30 * MINUTE;
const AGEING_FOR = 3 * 60 * MINUTE;

/** Readings younger than this are "recent": the summary and the "Last 3 hours" ranking use them. */
export const RECENT_MINUTES = AGEING_FOR / MINUTE;

export const FRESHNESS_LABELS: Record<Freshness, string> = {
  fresh: "Fresh",
  ageing: "Ageing",
  stale: "Stale: collect again",
};

export function freshness(observedAt: string, now: number): Freshness {
  const age = now - Date.parse(observedAt);
  if (age <= FRESH_FOR) return "fresh";
  if (age <= AGEING_FOR) return "ageing";
  return "stale";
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
