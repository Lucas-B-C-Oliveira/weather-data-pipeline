import type { NextRequest } from "next/server";
import { resilientFetch } from "@/lib/api/resilient-fetch";
import { env } from "@/lib/env";

/**
 * The weather CSV, served from this origin. It forwards the ranking parameters to the API, so
 * the file matches the ranking on screen.
 */
export async function GET(request: NextRequest) {
  const url = new URL("/v1/weather.csv", env.API_URL);
  url.search = request.nextUrl.search;

  const upstream = await resilientFetch(url, { cache: "no-store" }).catch(() => null);
  if (!upstream?.ok) {
    return new Response("The Weather API is not answering.", { status: 502 });
  }
  // The API names the file (see packages/file-naming); pass its name through unchanged.
  return new Response(upstream.body, {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": upstream.headers.get("Content-Disposition") ?? "attachment",
    },
  });
}
