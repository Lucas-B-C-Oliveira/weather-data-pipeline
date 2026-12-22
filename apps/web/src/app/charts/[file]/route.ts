import type { NextRequest } from "next/server";
import { env } from "@/env";
import { resilientFetch } from "@/lib/api/resilient-fetch";
import { METRICS } from "@/lib/ranking";

const FORMATS = { png: "image/png", svg: "image/svg+xml" } as const;

/**
 * `/charts/temperature.png` or `.svg`: the bar chart the API draws with matplotlib, served from
 * this origin so the page can show it and offer it as a download.
 */
export async function GET(request: NextRequest, ctx: RouteContext<"/charts/[file]">) {
  const { file } = await ctx.params;
  const [metric, format] = file.split(".");
  if (!Object.hasOwn(METRICS, metric) || !Object.hasOwn(FORMATS, format)) {
    return new Response("Unknown chart.", { status: 404 });
  }

  const url = new URL(`/v1/weather/charts/${metric}.${format}`, env.API_URL);
  const order = request.nextUrl.searchParams.get("order");
  if (order === "asc" || order === "desc") url.searchParams.set("order", order);
  const maxAge = request.nextUrl.searchParams.get("max_age_minutes");
  if (maxAge && /^\d{1,5}$/.test(maxAge)) url.searchParams.set("max_age_minutes", maxAge);
  // Only known values are passed on: the API is never sent anything the page did not mean.
  const ALLOWED: Record<string, string[]> = {
    theme: ["dark", "light"],
    temperature_unit: ["celsius", "fahrenheit"],
    wind_speed_unit: ["ms", "mph"],
  };
  for (const [name, values] of Object.entries(ALLOWED)) {
    const value = request.nextUrl.searchParams.get(name);
    if (value && values.includes(value)) url.searchParams.set(name, value);
  }

  const upstream = await resilientFetch(url, { cache: "no-store" }).catch(() => null);
  if (!upstream?.ok) {
    return new Response("The chart is not available.", { status: upstream?.status ?? 502 });
  }
  return new Response(upstream.body, {
    headers: {
      "Content-Type": FORMATS[format as keyof typeof FORMATS],
      "Cache-Control": "no-store",
      // The API names the file (see packages/file-naming); pass its name through unchanged.
      "Content-Disposition": upstream.headers.get("Content-Disposition") ?? "inline",
    },
  });
}
