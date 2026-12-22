import { DownloadIcon } from "lucide-react";
import type { RankedReading } from "@/lib/api/client";
import { METRICS, type Ranking } from "@/lib/ranking";

/**
 * The chart the API renders with matplotlib, for the ranking on screen. Its URL carries a version
 * of the data, so the browser fetches a new image whenever a collection changes the numbers.
 */
export function ChartFigure({
  ranking,
  readings,
}: {
  ranking: Ranking;
  readings: RankedReading[];
}) {
  const metric = METRICS[ranking.sort];
  const params = new URLSearchParams({ order: ranking.order, v: dataVersion(readings) });
  const chartUrl = (format: "png" | "svg") => `/charts/${ranking.sort}.${format}?${params}`;

  return (
    <figure className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <figcaption className="text-sm text-muted-foreground">
          {metric.label} by city, drawn by the API with matplotlib.
        </figcaption>
        <div className="flex gap-1">
          {(["png", "svg"] as const).map((format) => (
            <a
              key={format}
              href={chartUrl(format)}
              download={`${ranking.sort}.${format}`}
              className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm text-muted-foreground uppercase transition-colors hover:bg-secondary hover:text-foreground"
            >
              <DownloadIcon className="size-4" aria-hidden />
              {format}
            </a>
          ))}
        </div>
      </div>
      {/* biome-ignore lint/performance/noImgElement: a chart drawn by the API, not an asset to optimize */}
      <img
        src={chartUrl("svg")}
        alt={`Bar chart of ${metric.label.toLowerCase()} for ${readings.length} cities`}
        width={1200}
        height={Math.round((1.4 + 0.42 * readings.length) * 150)}
        className="h-auto w-full rounded-xl border border-border"
      />
    </figure>
  );
}

/** A short hash of what the chart shows. */
function dataVersion(readings: RankedReading[]): string {
  const text = readings
    .map((r) => `${r.city}${r.observed_at}${r.temperature_celsius}${r.humidity_percent}`)
    .join("|");
  let hash = 5381;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash, 33) ^ text.charCodeAt(i);
  return (hash >>> 0).toString(36);
}
