import { DownloadIcon } from "lucide-react";
import type { RankedReading } from "@/lib/api/client";
import { METRICS, type Ranking, rankingQuery } from "@/lib/ranking";
import type { Theme } from "@/lib/theme";
import { chartUnits, type Units } from "@/lib/units";
import { cn } from "@/lib/utils";

/** The API's default number of bars (apps/api/src/weather/api/routes/weather.py, CHART_BARS). */
const CHART_BARS = 50;

/**
 * The chart the API renders with matplotlib, for the ranking on screen. Its URL carries a version
 * of what it draws (cities, values, and which readings are over 3 hours old and by how many
 * hours), so the browser fetches a new image when any of that changes.
 *
 * The API draws it for a dark or a light page. Both versions are in the markup and CSS shows the
 * one of the current theme. Only the light one is lazy, so a browser may skip it while it stays
 * hidden; the dark one is always fetched, even on a light page.
 *
 * With every reading shown, a city whose reading is over 3 hours old has its age in its bar's
 * label (the API draws it), and the caption says how many there are and what that means.
 */
export function ChartFigure({
  ranking,
  readings,
  units,
}: {
  ranking: Ranking;
  readings: RankedReading[];
  units: Units;
}) {
  const metric = METRICS[ranking.sort];
  // The API draws the first 50 cities of the ranking unless asked for more (CHART_BARS).
  const bars = Math.min(readings.length, CHART_BARS);
  const chartUrl = (format: "png" | "svg", theme: Theme) =>
    `/charts/${ranking.sort}.${format}?${new URLSearchParams({
      order: ranking.order,
      ...(ranking.recent && { max_age_minutes: String(rankingQuery(ranking).max_age_minutes) }),
      theme,
      ...chartUnits(units),
      v: dataVersion(readings),
    })}`;
  const onlyIn = (theme: Theme) => (theme === "dark" ? "light:hidden" : "hidden light:flex");
  const old = readings.slice(0, bars).filter((r) => r.freshness.status === "stale").length;

  return (
    <figure className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <figcaption className="space-y-1 text-sm text-muted-foreground">
          <span className="block">{metric.label} by city, drawn by the API with matplotlib.</span>
          {old > 0 && (
            <span className="block text-status-partial">
              {old === 1 ? "One city has" : `${old} cities have`} a reading more than 3 hours old,
              marked with its age: the weather then, not now.
            </span>
          )}
        </figcaption>
        {(["dark", "light"] as const).map((theme) => (
          <div key={theme} className={cn("flex gap-1", onlyIn(theme))}>
            {(["png", "svg"] as const).map((format) => (
              <a
                key={format}
                href={chartUrl(format, theme)}
                download
                className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm text-muted-foreground uppercase transition-colors hover:bg-secondary hover:text-foreground"
              >
                <DownloadIcon className="size-4" aria-hidden />
                {format}
              </a>
            ))}
          </div>
        ))}
      </div>
      {/* On a phone the chart keeps a readable width and scrolls sideways. */}
      <div className="overflow-x-auto rounded-xl border border-border">
        {(["dark", "light"] as const).map((theme) => (
          // biome-ignore lint/performance/noImgElement: a chart drawn by the API, not an asset to optimize
          <img
            key={theme}
            src={chartUrl("svg", theme)}
            alt={`Bar chart of ${metric.label.toLowerCase()} for ${bars} cities`}
            width={1200}
            height={Math.round((1.4 + 0.42 * bars) * 150)}
            loading={theme === "light" ? "lazy" : undefined}
            className={cn(
              "h-auto w-full min-w-[36rem]",
              theme === "dark" ? "light:hidden" : "hidden light:block",
            )}
          />
        ))}
      </div>
    </figure>
  );
}

/** A short hash of what the chart shows, its old readings' ages in whole hours included. */
function dataVersion(readings: RankedReading[]): string {
  const text = readings
    .map((r) =>
      [
        r.city_id,
        r.display_name,
        r.observed_at,
        r.temperature_celsius,
        r.humidity_percent,
        r.wind_speed_mps,
        r.freshness.status === "stale" ? Math.floor(r.freshness.age_minutes / 60) : "",
      ].join(" "),
    )
    .join("|");
  let hash = 5381;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash, 33) ^ text.charCodeAt(i);
  return (hash >>> 0).toString(36);
}
