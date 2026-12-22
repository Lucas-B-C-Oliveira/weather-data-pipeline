import { DownloadIcon } from "lucide-react";
import Link from "next/link";
import { ScrollIntoView } from "@/components/scroll-into-view";
import { ChartFigure } from "@/components/weather/chart-figure";
import { QualityFlag } from "@/components/weather/quality-flag";
import type { Metric } from "@/lib/api/client";
import { flag, formatNumber, formatUtcTime } from "@/lib/format";
import { barLengths, METRICS, type Ranking, rankingHref } from "@/lib/ranking";
import { thermalColor } from "@/lib/thermal";
import { cn } from "@/lib/utils";
import { getWeather } from "@/lib/weather";

/**
 * Cities ranked by one metric. Bar length is the metric; bar colour is always the temperature,
 * so every row reads on two scales at once.
 */
export async function RankingTable({
  ranking,
  collected,
}: {
  ranking: Ranking;
  /** Cities of the collection that just ran, lower-cased: they are highlighted. */
  collected: Set<string>;
}) {
  const readings = await getWeather(ranking);
  const firstCollected = readings.find((r) => collected.has(r.city.toLowerCase()))?.city;
  const metric = METRICS[ranking.sort];
  const lengths = barLengths(readings.map(metric.value));

  return (
    <section aria-labelledby="ranking-title" className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <h2 id="ranking-title" className="font-display text-2xl font-semibold tracking-tight">
          Ranking
        </h2>
        <RankingControls ranking={ranking} />
      </header>

      {readings.length === 0 ? (
        <p className="rounded-xl border border-dashed px-5 py-10 text-center text-muted-foreground">
          Cities appear here after the first collection.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-separate border-spacing-0 text-sm tabular-nums">
            <caption className="sr-only">
              Cities by {metric.label.toLowerCase()},{" "}
              {ranking.order === "desc" ? "highest" : "lowest"} first
            </caption>
            <thead className="text-left text-muted-foreground">
              <tr>
                <th scope="col" className="w-10 pb-3 font-normal">
                  <span className="sr-only">Rank</span>
                </th>
                <th scope="col" className="pb-3 font-normal">
                  City
                </th>
                <th scope="col" className="hidden pb-3 font-normal sm:table-cell">
                  <span className="sr-only">{metric.label} bar</span>
                </th>
                <Th active={ranking.sort === "temperature"}>Temperature</Th>
                <Th active={ranking.sort === "humidity"}>Humidity</Th>
                <Th active={ranking.sort === "wind_speed"}>Wind</Th>
                <th
                  scope="col"
                  className="hidden pb-3 text-right font-normal whitespace-nowrap lg:table-cell"
                >
                  Observed
                </th>
              </tr>
            </thead>
            <tbody>
              {readings.map((reading, index) => (
                <tr
                  key={reading.city}
                  className={cn(
                    "transition-colors duration-700",
                    collected.has(reading.city.toLowerCase()) && "bg-secondary/70",
                  )}
                >
                  <Td className="text-muted-foreground">{reading.rank}</Td>
                  <Td className="font-medium whitespace-nowrap">
                    <span aria-hidden className="mr-2">
                      {flag(reading.country_code)}
                    </span>
                    {reading.city}
                    <QualityFlag quality={reading.quality} />
                    {collected.has(reading.city.toLowerCase()) && (
                      <span className="ml-2 text-xs font-normal text-status-succeeded">
                        Just collected
                      </span>
                    )}

                    {reading.city === firstCollected && <ScrollIntoView />}
                  </Td>
                  <Td className="hidden w-[32%] sm:table-cell">
                    <div
                      className="bar-grow h-2 rounded-full"
                      style={{
                        width: `${lengths[index] * 100}%`,
                        backgroundColor: thermalColor(reading.temperature_celsius),
                        animationDelay: `${index * 40}ms`,
                      }}
                    />
                  </Td>
                  <Value
                    active={ranking.sort === "temperature"}
                    primary={`${formatNumber(reading.temperature_celsius)} °C`}
                    secondary={`${formatNumber(reading.temperature_fahrenheit)} °F`}
                  />
                  <Value
                    active={ranking.sort === "humidity"}
                    primary={`${formatNumber(reading.humidity_percent, 0)}%`}
                  />
                  <Value
                    active={ranking.sort === "wind_speed"}
                    primary={`${formatNumber(reading.wind_speed_mps)} m/s`}
                    secondary={`${formatNumber(reading.wind_speed_mph)} mph`}
                  />
                  <Td className="hidden text-right whitespace-nowrap text-muted-foreground lg:table-cell">
                    <time dateTime={reading.observed_at}>{formatUtcTime(reading.observed_at)}</time>
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {readings.length > 0 && <ChartFigure ranking={ranking} readings={readings} />}
    </section>
  );
}

function RankingControls({ ranking }: { ranking: Ranking }) {
  const flipped = {
    ...ranking,
    order: ranking.order === "desc" ? "asc" : "desc",
  } as const;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <nav aria-label="Rank by" className="flex rounded-lg bg-secondary p-1">
        {(Object.keys(METRICS) as Metric[]).map((sort) => (
          <Link
            key={sort}
            href={rankingHref({ ...ranking, sort })}
            scroll={false}
            aria-current={sort === ranking.sort ? "page" : undefined}
            className={cn(
              "rounded-md px-3 py-1.5 text-muted-foreground transition-colors hover:text-foreground",
              "aria-[current=page]:bg-background aria-[current=page]:text-foreground",
            )}
          >
            {METRICS[sort].label}
          </Link>
        ))}
      </nav>
      <Link
        href={rankingHref(flipped)}
        scroll={false}
        className="rounded-lg px-3 py-2 text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
      >
        {ranking.order === "desc" ? "Highest first" : "Lowest first"}
      </Link>
      <a
        href={`/weather.csv?${new URLSearchParams({ sort_by: ranking.sort, order: ranking.order })}`}
        download
        className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
      >
        <DownloadIcon className="size-4" aria-hidden />
        CSV
      </a>
    </div>
  );
}

function Th({ active, children }: { active: boolean; children: React.ReactNode }) {
  return (
    <th scope="col" className={cn("pr-4 pb-3 text-right font-normal", active && "text-foreground")}>
      {children}
    </th>
  );
}

function Td({ className, children }: { className?: string; children?: React.ReactNode }) {
  return (
    <td className={cn("border-t border-border py-3.5 pr-4 last:pr-0", className)}>{children}</td>
  );
}

function Value({
  active,
  primary,
  secondary,
}: {
  active: boolean;
  primary: string;
  secondary?: string;
}) {
  return (
    <Td className="text-right whitespace-nowrap">
      <span className={cn(active ? "font-medium text-foreground" : "text-muted-foreground")}>
        {primary}
      </span>
      {secondary && (
        <span className="ml-2 hidden text-muted-foreground/70 md:inline">{secondary}</span>
      )}
    </Td>
  );
}

export function RankingSkeleton() {
  return (
    <div className="space-y-5" aria-hidden>
      <div className="h-9 w-40 animate-pulse rounded-lg bg-muted" />
      {PLACEHOLDER_WIDTHS.map((width) => (
        <div
          key={width}
          className="h-10 animate-pulse rounded-lg bg-muted/60"
          style={{ width: `${width}%` }}
        />
      ))}
    </div>
  );
}

/** Shrinking placeholder rows, echoing a ranking while the data loads. */
const PLACEHOLDER_WIDTHS = [100, 92, 84, 76, 68, 60];
