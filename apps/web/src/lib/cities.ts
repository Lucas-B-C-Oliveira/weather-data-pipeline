/**
 * A name does not say which city it is: there are many Springfields. These helpers add what does
 * (region and country) wherever a name alone would be ambiguous.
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

/** "Missouri, United States": what tells a city from its namesakes. The region is left out when it
 * only repeats the name ("Tokyo, Tokyo"). */
export function qualifier(place: Place): string {
  const parts = [
    place.region && plain(place.region) !== plain(place.name) ? place.region : null,
    place.country ?? place.country_code,
  ];
  return parts.filter(Boolean).join(", ");
}

/** "Springfield, Missouri, United States". The API names failed cities the same way. */
export function fullName(place: Place): string {
  return [place.name, qualifier(place)].filter(Boolean).join(", ");
}

/** Lower-cased names that appear more than once: those need their qualifier to be told apart. */
export function repeatedNames(places: { name: string }[]): Set<string> {
  const seen = new Set<string>();
  const repeated = new Set<string>();
  for (const { name } of places) {
    const key = name.toLowerCase();
    if (seen.has(key)) repeated.add(key);
    seen.add(key);
  }
  return repeated;
}

/** The name, plus "(Missouri, United States)" when another place shown has the same name. */
export function distinctName(place: Place, repeated: Set<string>): string {
  const extra = repeated.has(place.name.toLowerCase()) ? qualifier(place) : "";
  return extra ? `${place.name} (${extra})` : place.name;
}

/** A reading names its city `city`; as a place, that is its `name`. */
export function placeOf(reading: {
  city: string;
  region?: string | null;
  country?: string | null;
  country_code?: string | null;
}): Place {
  return {
    name: reading.city,
    region: reading.region,
    country: reading.country,
    country_code: reading.country_code,
  };
}

type Run = {
  resolutions: { query: string; city: Place & { id: string } }[];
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
