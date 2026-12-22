import type { NextRequest } from "next/server";
import { env } from "@/lib/env";
import { METRICS } from "@/lib/ranking";

/**
 * `/charts/temperature.png`: the bar chart the API draws with matplotlib, served from this origin
 * so the page can show it and offer it as a download.
 */
export async function GET(request: NextRequest, ctx: RouteContext<"/charts/[file]">) {
  const { file } = await ctx.params;
  const metric = file.replace(/\.png$/, "");
  if (!file.endsWith(".png") || !Object.hasOwn(METRICS, metric)) {
    return new Response("Unknown chart.", { status: 404 });
  }

  const url = new URL(`/v1/weather/charts/${metric}.png`, env.API_URL);
  const order = request.nextUrl.searchParams.get("order");
  if (order === "asc" || order === "desc") url.searchParams.set("order", order);

  const upstream = await fetch(url, { cache: "no-store" }).catch(() => null);
  if (!upstream?.ok) {
    return new Response("The chart is not available.", { status: upstream?.status ?? 502 });
  }
  return new Response(upstream.body, {
    headers: { "Content-Type": "image/png", "Cache-Control": "no-store" },
  });
}
