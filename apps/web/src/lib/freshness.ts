/**
 * How current a reading is. Open-Meteo refreshes current weather every 15 minutes, so a reading is
 * fresh for two refreshes, ageing for a few hours, then stale: worth collecting again.
 */
export type Freshness = "fresh" | "ageing" | "stale";

const MINUTE = 60_000;
const FRESH_FOR = 30 * MINUTE;
const AGEING_FOR = 3 * 60 * MINUTE;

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
