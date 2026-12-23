import { ArrowDownIcon, ArrowUpIcon, DownloadIcon } from "lucide-react";
import Link from "next/link";
import { connection } from "next/server";
import { ScrollIntoView } from "@/components/scroll-into-view";
import { ChartFigure } from "@/components/weather/chart-figure";
import { FreshnessBadge } from "@/components/weather/freshness-badge";
import { QualityFlag } from "@/components/weather/quality-flag";
import type { Metric, Order, RankedReading } from "@/lib/api/client";
import { splitDisplayName } from "@/lib/cities";
import { flag, formatNumber } from "@/lib/format";
import {
  barLengths,
  cityHref,
  METRICS,
  type Ranking,
  rankingHref,
  rankingQuery,
} from "@/lib/ranking";
import { thermalColor } from "@/lib/thermal";
import { type Parts, temperatureParts, type Units, windParts } from "@/lib/units";
import { getUnits } from "@/lib/units-server";
import { cn } from "@/lib/utils";
import { getWeather } from "@/lib/weather";

/**
 * Cities ranked by one metric. Bar length is the metric; bar colour is always the temperature,
 * so every row reads on two scales at once.
 *
 * On a phone only the ranked metric keeps its column; the other two move under the city's name.
 */
export async function RankingTable({
  ranking,
  collected,
}: {
  ranking: Ranking;
  /** Cities of the collection that just ran, by id or lower-cased name: they are highlighted. */
  collected: Set<string>;
}) {
  await connection();
  const [readings, units] = await Promise.all([getWeather(ranking), getUnits()]);
  const wasCollected = (r: RankedReading) =>
    collected.has(r.city_id) || collected.has(r.city.toLowerCase());
  const firstCollected = readings.find(wasCollected)?.city_id;
  const metric = METRICS[ranking.sort];
  const lengths = barLengths(readings.map(metric.value));
  const others = (Object.keys(METRICS) as Metric[]).filter((m) => m !== ranking.sort);

  return (
    <section aria-labelledby="ranking-title" className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <h2 id="ranking-title" className="font-display text-2xl font-semibold tracking-tight">
          Ranking
        </h2>
        <RankingControls ranking={ranking} units={units} />
      </header>

      {readings.length === 0 ? (
        <p className="rounded-xl border border-dashed px-5 py-10 text-center text-muted-foreground">
          {ranking.recent ? (
            <>
              No city has a reading from the last 3 hours. Collect again, or{" "}
              <Link
                href={rankingHref({ ...ranking, recent: false })}
                scroll={false}
                className="text-foreground underline underline-offset-4"
              >
                show every reading
              </Link>
              .
            </>
          ) : (
            "Cities appear here after the first collection."
          )}
        </p>
      ) : (
        <table className="w-full border-separate border-spacing-0 text-sm tabular-nums">
          <caption className="sr-only">
            Cities by {metric.label.toLowerCase()}, {metric.orders[ranking.order].toLowerCase()}{" "}
            first
          </caption>
          <thead className="text-left text-muted-foreground">
            <tr>
              <th scope="col" className="w-8 pb-3 font-normal">
                <span className="sr-only">Rank</span>
              </th>
              <th scope="col" className="pb-3 font-normal">
                City
              </th>
              <th scope="col" className="hidden pb-3 font-normal sm:table-cell">
                <span className="sr-only">{metric.label} bar</span>
              </th>
              {(Object.keys(METRICS) as Metric[]).map((m) => (
                <th
                  key={m}
                  scope="col"
                  className={cn(
                    "pr-4 pb-3 text-right font-normal last:pr-0",
                    m === ranking.sort ? "text-foreground" : "hidden sm:table-cell",
                  )}
                >
                  {METRICS[m].label}
                </th>
              ))}
              <th
                scope="col"
                className="hidden pb-3 text-right font-normal whitespace-nowrap lg:table-cell"
              >
                Updated
              </th>
            </tr>
          </thead>
          <tbody>
            {readings.map((reading, index) => {
              const justCollected = wasCollected(reading);
              return (
                <tr
                  key={reading.city_id}
                  className={cn(
                    "transition-colors duration-700",
                    justCollected && "bg-secondary/70",
                  )}
                >
                  <Td className="text-muted-foreground">{reading.rank}</Td>
                  <Td>
                    <CityName reading={reading} justCollected={justCollected} />
                    <p className="mt-0.5 text-xs text-muted-foreground sm:hidden">
                      {others.map((m) => valueParts(reading, m, units).primary).join(" · ")}
                    </p>
                    {/* Below the "Updated" column's breakpoint the age still shows, under the name. */}
                    <p className="mt-0.5 text-xs text-muted-foreground lg:hidden">
                      <FreshnessBadge
                        observedAt={reading.observed_at}
                        freshness={reading.freshness.status}
                      />
                    </p>
                    {reading.city_id === firstCollected && <ScrollIntoView />}
                  </Td>
                  <Td className="hidden w-[30%] sm:table-cell">
                    <div
                      className="bar-grow h-2 rounded-full"
                      style={{
                        width: `${lengths[index] * 100}%`,
                        backgroundColor: thermalColor(reading.temperature_celsius),
                        animationDelay: `${index * 40}ms`,
                      }}
                    />
                  </Td>
                  {(Object.keys(METRICS) as Metric[]).map((m) => (
                    <Td
                      key={m}
                      className={cn(
                        "text-right whitespace-nowrap",
                        m !== ranking.sort && "hidden sm:table-cell",
                      )}
                    >
                      <span
                        className={cn(
                          m === ranking.sort
                            ? "font-medium text-foreground"
                            : "text-muted-foreground",
                        )}
                      >
                        {valueParts(reading, m, units).primary}
                      </span>
                      {valueParts(reading, m, units).secondary && (
                        <span className="ml-2 hidden text-muted-foreground/70 md:inline">
                          {valueParts(reading, m, units).secondary}
                        </span>
                      )}
                    </Td>
                  ))}
                  <Td className="hidden text-right whitespace-nowrap text-muted-foreground lg:table-cell">
                    <FreshnessBadge
                      observedAt={reading.observed_at}
                      freshness={reading.freshness.status}
                    />
                  </Td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {readings.length > 0 && <ChartFigure ranking={ranking} readings={readings} units={units} />}
    </section>
  );
}

/**
 * The city on one line, cut short with an ellipsis if it must (the full name in its tooltip), and
 * the place that tells namesakes apart on a quiet second line: "Springfield", then "Missouri,
 * United States". The API's `display_name` decides whether a place is needed at all.
 */
/** How wide a city's name may grow: past it, an ellipsis. A table cell grows with its content, so
 * the cap is on the text; it leaves the bar its room beside the name on wider screens. */
const NAME_WIDTH = "max-w-52 sm:max-w-48";

function CityName({ reading, justCollected }: { reading: RankedReading; justCollected: boolean }) {
  const { name, place } = splitDisplayName(reading);
  return (
    <>
      <div className={cn("flex items-center gap-x-2 font-medium", NAME_WIDTH)}>
        <Link
          href={cityHref(reading.city_id)}
          title={reading.display_name}
          className="truncate underline-offset-4 hover:underline focus-visible:underline"
        >
          <span aria-hidden className="mr-2">
            {flag(reading.country_code)}
          </span>
          {name}
          {place && <span className="sr-only"> ({place})</span>}
        </Link>
        <QualityFlag quality={reading.quality} />
        {justCollected && (
          <span className="shrink-0 text-xs font-normal whitespace-nowrap text-status-succeeded">
            Just collected
          </span>
        )}
      </div>
      {place && (
        <p
          aria-hidden
          className={cn("mt-0.5 truncate text-xs text-muted-foreground", NAME_WIDTH)}
          title={place}
        >
          {place}
        </p>
      )}
    </>
  );
}

/** The metric in the units picked: "31.7 °C" and, when both are picked, "89.1 °F". */
function valueParts(reading: RankedReading, metric: Metric, units: Units): Parts {
  switch (metric) {
    case "temperature":
      return temperatureParts(reading, units.temperature);
    case "humidity":
      return { primary: `${formatNumber(reading.humidity_percent, 0)}%` };
    case "wind_speed":
      return windParts(reading, units.windSpeed);
  }
}

const ORDER_ICONS: Record<Order, typeof ArrowDownIcon> = {
  desc: ArrowDownIcon,
  asc: ArrowUpIcon,
};

/** Two segmented controls, metric and order, so the selected option reads as a state. */
function RankingControls({ ranking, units }: { ranking: Ranking; units: Units }) {
  const metric = METRICS[ranking.sort];
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <Segmented label="Rank by">
        {(Object.keys(METRICS) as Metric[]).map((sort) => (
          <SegmentLink
            key={sort}
            href={rankingHref({ ...ranking, sort })}
            current={sort === ranking.sort}
          >
            {METRICS[sort].label}
          </SegmentLink>
        ))}
      </Segmented>
      <Segmented label="Order">
        {(["desc", "asc"] as const).map((order) => {
          const Icon = ORDER_ICONS[order];
          return (
            <SegmentLink
              key={order}
              href={rankingHref({ ...ranking, order })}
              current={order === ranking.order}
            >
              <Icon className="size-3.5" aria-hidden />
              {metric.orders[order]}
            </SegmentLink>
          );
        })}
      </Segmented>
      <Segmented label="Readings">
        {[true, false].map((recent) => (
          <SegmentLink
            key={String(recent)}
            href={rankingHref({ ...ranking, recent })}
            current={recent === ranking.recent}
          >
            {recent ? "Last 3 hours" : "All"}
          </SegmentLink>
        ))}
      </Segmented>
      <a
        href={`/weather.csv?${new URLSearchParams({
          ...Object.fromEntries(
            Object.entries(rankingQuery(ranking)).map(([key, value]) => [key, String(value)]),
          ),
          temperature_unit: units.temperature,
          wind_speed_unit: units.windSpeed,
        })}`}
        download
        className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
      >
        <DownloadIcon className="size-4" aria-hidden />
        CSV
      </a>
    </div>
  );
}

function Segmented({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <nav aria-label={label} className="flex rounded-lg bg-secondary p-1">
      {children}
    </nav>
  );
}

function SegmentLink({
  href,
  current,
  children,
}: {
  href: string;
  current: boolean;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={href}
      scroll={false}
      aria-current={current ? "page" : undefined}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground",
        "aria-[current=page]:bg-background aria-[current=page]:text-foreground aria-[current=page]:shadow-sm",
      )}
    >
      {children}
    </Link>
  );
}

function Td({ className, children }: { className?: string; children?: React.ReactNode }) {
  return (
    <td
      className={cn(
        "border-t border-border py-3.5 pr-4 align-top last:pr-0 sm:align-middle",
        className,
      )}
    >
      {children}
    </td>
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
