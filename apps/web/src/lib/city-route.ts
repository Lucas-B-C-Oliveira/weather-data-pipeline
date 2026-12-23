/** What a `/cities/<segment>` request is, given the cities the API knows. */
export type CityRoute = { kind: "known" } | { kind: "renamed"; id: string } | { kind: "unknown" };

/**
 * A segment is a city id (`geonames:4250542`), or a name from a link made before ids existed
 * (`Lisbon`), which still leads to its city while the name belongs to one city only.
 */
export function routeCity(segment: string, cities: { id: string; name: string }[]): CityRoute {
  if (cities.some((city) => city.id === segment)) return { kind: "known" };
  if (segment.includes(":")) return { kind: "unknown" };
  const named = cities.filter((city) => city.name.toLowerCase() === segment.toLowerCase());
  return named.length === 1 ? { kind: "renamed", id: named[0].id } : { kind: "unknown" };
}
