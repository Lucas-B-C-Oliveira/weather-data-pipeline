/**
 * Which city a run's failure is about. How a city is *named* is not decided here: the API sends
 * every city's `display_name` (its name alone when that identifies it, otherwise with its region
 * and country), the same in its JSON, its CSV and its charts, and the app shows it as is.
 */

type Place = {
  name: string;
  region?: string | null;
  country?: string | null;
  country_code?: string | null;
};

/** Case and accents ignored: a region "Asuncion" only repeats the city "Asunción". */
function plain(text: string): string {
  return text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
}

/** A reading's `display_name` as the city's name and the place in its parentheses, if any:
 * "Springfield (Missouri, United States)" is "Springfield" and "Missouri, United States". The API
 * builds it as `name (place)`, `name (place, id)` or `name (id)` (apps/api/src/weather/models.py,
 * `CityNames`). */
export function splitDisplayName(reading: { city: string; display_name: string }): {
  name: string;
  place: string | null;
} {
  const prefix = `${reading.city} (`;
  const { display_name: shown } = reading;
  if (shown.startsWith(prefix) && shown.endsWith(")")) {
    return { name: reading.city, place: shown.slice(prefix.length, -1) };
  }
  return { name: shown, place: null };
}

/** "Springfield, Missouri, United States": how the API names a city whose weather could not be
 * fetched, in `failures` (the region is left out when it only repeats the name). */
export function fullName(place: Place): string {
  const parts = [
    place.name,
    place.region && plain(place.region) !== plain(place.name) ? place.region : null,
    place.country ?? place.country_code,
  ];
  return parts.filter(Boolean).join(", ");
}

type Run = {
  resolutions: { query: string; city: Place & { id: string; display_name: string } }[];
  failures: { city: string; reason: string }[];
};

/** Why a requested city failed, if it did: the API names it by its request when it was not found,
 * by its full name when its weather could not be fetched. */
export function failureOf(run: Run, resolution: Run["resolutions"][number]): string | undefined {
  const names = new Set([resolution.query, fullName(resolution.city)]);
  return run.failures.find((failure) => names.has(failure.city))?.reason;
}

/** The places a run collected, in request order, each once. */
export function collectedPlaces(run: Run): Run["resolutions"][number]["city"][] {
  const places = new Map<string, Run["resolutions"][number]["city"]>();
  for (const resolution of run.resolutions) {
    if (!failureOf(run, resolution)) places.set(resolution.city.id, resolution.city);
  }
  return [...places.values()];
}
