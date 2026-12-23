import { type NextRequest, NextResponse } from "next/server";
import { env } from "@/env";
import { routeCity } from "@/lib/city-route";
import { cityHref } from "@/lib/ranking";

/** No route serves it, so Next.js answers it `404` with `app/not-found.tsx`. */
const UNKNOWN_CITY = "/_unknown-city";

/**
 * City pages answer with the right status. With Cache Components the page's shell streams first,
 * so a `notFound()` inside it keeps a `200`; the check must run before the response starts, here
 * (node_modules/next/dist/docs/app/api-reference/functions/not-found.md, and file-conventions/
 * proxy.md, "Producing a response"). A city with no reading (unknown, or predefined but never
 * collected) and a malformed address are rewritten to an address no route serves, which Next.js
 * answers `404` with `app/not-found.tsx` (a rewrite's own `status` is not kept); a link by name to
 * a unique city is a permanent redirect to its id. If the API cannot be asked, the request goes on
 * and the page itself says what failed.
 */
export async function proxy(request: NextRequest) {
  // A Server Action (a POST to the same path) needs no status, and the page shows its own
  // not-found UI: keyed on the method, a public part of the request. Prefetches skip the proxy
  // (see `config`). A client navigation is a GET with no documented header to tell it apart, so it
  // is checked too: one call to the API, bounded at 3 s.
  if (request.method !== "GET" && request.method !== "HEAD") return NextResponse.next();
  const notFound = () => NextResponse.rewrite(new URL(UNKNOWN_CITY, request.url));
  let segment: string;
  try {
    segment = decodeURIComponent(request.nextUrl.pathname.split("/")[2] ?? "");
  } catch {
    return notFound();
  }

  try {
    if (segment.includes(":")) {
      // An id: the page has something to show only if the city has a reading. A city found with
      // one is remembered for a minute, so repeated visits cost the API nothing (readings are
      // never deleted, bar a legacy id moving to its GeoNames id).
      if ((knownCities.get(segment) ?? 0) > Date.now()) return NextResponse.next();
      const readings = await ask<{ items: unknown[] }>(
        `/v1/readings?${new URLSearchParams({ city_id: segment, limit: "1" })}`,
      );
      if (readings === undefined) return NextResponse.next();
      if (readings.items.length === 0) return notFound();
      remember(segment);
      return NextResponse.next();
    }
    const cities = await ask<{ id: string; name: string }[]>("/v1/cities");
    if (cities === undefined) return NextResponse.next();
    const route = routeCity(segment, cities);
    if (route.kind === "renamed") {
      return NextResponse.redirect(new URL(cityHref(route.id), request.url), 308);
    }
    return notFound();
  } catch {
    return NextResponse.next();
  }
}

/** City ids known to have readings, until when (ms). Bounded: the oldest is dropped first. */
const knownCities = new Map<string, number>();
const REMEMBER_MS = 60_000;
const MAX_REMEMBERED = 1_000;

function remember(cityId: string) {
  knownCities.delete(cityId);
  knownCities.set(cityId, Date.now() + REMEMBER_MS);
  if (knownCities.size > MAX_REMEMBERED) {
    knownCities.delete(knownCities.keys().next().value as string);
  }
}

/** The API's JSON answer, or `undefined` when it gave none in time. */
async function ask<T>(path: string): Promise<T | undefined> {
  const response = await fetch(new URL(path, env.API_URL), {
    signal: AbortSignal.timeout(3_000),
  });
  return response.ok ? ((await response.json()) as T) : undefined;
}

/** Prefetches skip the proxy, by the headers Next.js documents for that
 * (node_modules/next/dist/docs/app/api-reference/file-conventions/proxy.md, "Matcher"). */
export const config = {
  matcher: [
    {
      source: "/cities/:city",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
