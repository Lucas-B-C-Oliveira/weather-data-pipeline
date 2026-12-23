import { ArrowLeftIcon } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { PageShell } from "@/components/page-shell";
import { FreshnessBadge } from "@/components/weather/freshness-badge";
import { HistoryChart, type HistoryPoint } from "@/components/weather/history-chart";
import { QualityFlag } from "@/components/weather/quality-flag";
import { UnitControls } from "@/components/weather/unit-controls";
import type { Reading } from "@/lib/api/client";
import { flag, formatNumber, formatUtcTime } from "@/lib/format";
import { dayTo, latestReading } from "@/lib/freshness";
import { cityHref } from "@/lib/ranking";
import { thermalColor } from "@/lib/thermal";
import { temperatureParts, windParts } from "@/lib/units";
import { getUnits } from "@/lib/units-server";
import { getCityHistory, getCityIdsNamed } from "@/lib/weather";

type Props = PageProps<"/cities/[city]">;

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  await connection();
  const history = await getCityHistory(decodeURIComponent((await params).city));
  const name = history[0]?.display_name ?? "City";
  return { title: `${name} · Weather Pipeline` };
}

/** One city: its latest reading, how it moved over the last day, and the readings of that day behind it. */
export default function CityPage({ params }: Props) {
  return (
    <PageShell>
      <Link
        href="/"
        className="-mb-8 inline-flex w-fit items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeftIcon className="size-4" aria-hidden />
        All cities
      </Link>
      <Suspense fallback={<CitySkeleton />}>
        <CityHistory params={params} />
      </Suspense>
    </PageShell>
  );
}

/** The URL holds the city's id (`/cities/geonames:4250542`): a name may belong to several cities. */
async function CityHistory({ params }: Pick<Props, "params">) {
  const cityId = decodeURIComponent((await params).city);
  await connection();
  const [history, units] = await Promise.all([getCityHistory(cityId), getUnits()]);
  if (history.length === 0) {
    // A link by name (`/cities/Lisbon`, from before ids) still works while the name is unique.
    const ids = cityId.includes(":") ? [] : await getCityIdsNamed(cityId);
    if (ids.length === 1) redirect(cityHref(ids[0]));
    notFound();
  }

  // The newest reading not stamped in the future (one beyond the clock skew stays only in the API's history, not on this page).
  const latest = latestReading(history, Date.now());
  const fahrenheit = units.temperature === "fahrenheit";
  const mph = units.windSpeed === "mph";
  const temperature = temperatureParts(latest, units.temperature);
  const wind = windParts(latest, units.windSpeed);
  // The day up to its latest reading, not up to now: a city collected days ago still shows its day.
  const readings = dayTo(latest, history);
  const series = (value: (r: Reading) => number): HistoryPoint[] =>
    readings.map((r) => ({
      time: Date.parse(r.observed_at),
      value: value(r),
      observedAt: r.observed_at,
      color: thermalColor(r.temperature_celsius),
    }));

  return (
    <>
      <section aria-labelledby="city-title" className="space-y-6">
        <div className="flex flex-col-reverse gap-6 sm:flex-row sm:items-start sm:justify-between">
          <div className="space-y-3">
            <h1
              id="city-title"
              className="font-display text-4xl leading-[1.05] font-semibold tracking-[-0.03em] sm:text-6xl"
            >
              <span aria-hidden className="mr-3">
                {flag(latest.country_code)}
              </span>
              {latest.display_name}
            </h1>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
              <span className="tabular-nums">
                {formatNumber(latest.latitude, 2)}, {formatNumber(latest.longitude, 2)}
              </span>
              <FreshnessBadge observedAt={latest.observed_at} freshness={latest.freshness.status} />
              <QualityFlag quality={latest.quality} />
            </div>
          </div>
          <UnitControls units={units} className="justify-end self-end sm:self-start" />
        </div>
        <dl className="grid grid-cols-3 gap-4 sm:max-w-2xl">
          <Stat
            label="Temperature"
            value={temperature.primary}
            detail={temperature.secondary}
            color={thermalColor(latest.temperature_celsius)}
          />
          <Stat label="Humidity" value={`${formatNumber(latest.humidity_percent, 0)}%`} />
          <Stat label="Wind" value={wind.primary} detail={wind.secondary} />
        </dl>
      </section>

      <section aria-labelledby="history-title" className="space-y-5">
        <div className="space-y-1">
          <h2 id="history-title" className="font-display text-2xl font-semibold tracking-tight">
            Up to 24 hours before the latest reading
          </h2>
          <p className="text-sm text-muted-foreground">
            {readings.length === 1
              ? "One reading so far. Collect this city again later to see it change."
              : `${readings.length} readings, one per 15-minute window collected: those of its 96 newest within 24 hours of the latest.`}
          </p>
        </div>
        <div className="grid gap-4 md:grid-cols-3">
          <HistoryChart
            title="Temperature"
            unit={fahrenheit ? " °F" : " °C"}
            minSpan={fahrenheit ? 4 : 2}
            points={series((r) => (fahrenheit ? r.temperature_fahrenheit : r.temperature_celsius))}
          />
          <HistoryChart
            title="Humidity"
            unit="%"
            fractionDigits={0}
            minSpan={10}
            points={series((r) => r.humidity_percent)}
          />
          <HistoryChart
            title="Wind"
            unit={mph ? " mph" : " m/s"}
            minSpan={mph ? 4 : 2}
            points={series((r) => (mph ? r.wind_speed_mph : r.wind_speed_mps))}
          />
        </div>
      </section>

      <section aria-labelledby="readings-title" className="space-y-5">
        <h2 id="readings-title" className="font-display text-2xl font-semibold tracking-tight">
          Readings
        </h2>
        <table className="w-full border-separate border-spacing-0 text-sm tabular-nums">
          <caption className="sr-only">
            Readings of {latest.city} in the 24 hours to the latest, newest first
          </caption>
          <thead className="text-muted-foreground">
            <tr>
              <th scope="col" className="pb-3 text-left font-normal">
                Valid at
              </th>
              <th scope="col" className="pr-4 pb-3 text-right font-normal">
                Temperature
              </th>
              <th scope="col" className="pr-4 pb-3 text-right font-normal">
                Humidity
              </th>
              <th scope="col" className="pb-3 text-right font-normal">
                Wind
              </th>
            </tr>
          </thead>
          <tbody>
            {readings.map((r) => (
              <tr key={r.observed_at}>
                <td className="border-t border-border py-3 pr-4 whitespace-nowrap">
                  {formatUtcTime(r.observed_at)}
                  <QualityFlag quality={r.quality} />
                </td>
                <td className="border-t border-border py-3 pr-4 text-right whitespace-nowrap">
                  <PartsCell parts={temperatureParts(r, units.temperature)} />
                </td>
                <td className="border-t border-border py-3 pr-4 text-right">
                  {formatNumber(r.humidity_percent, 0)}%
                </td>
                <td className="border-t border-border py-3 text-right whitespace-nowrap">
                  <PartsCell parts={windParts(r, units.windSpeed)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

function PartsCell({ parts }: { parts: { primary: string; secondary?: string } }) {
  return (
    <>
      {parts.primary}
      {parts.secondary && (
        <span className="ml-2 hidden text-muted-foreground/70 sm:inline">{parts.secondary}</span>
      )}
    </>
  );
}

function Stat({
  label,
  value,
  detail,
  color,
}: {
  label: string;
  value: string;
  detail?: string;
  color?: string;
}) {
  return (
    <div className="space-y-1 border-l-2 pl-3" style={color ? { borderColor: color } : undefined}>
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="font-display text-2xl font-semibold tabular-nums sm:text-3xl">{value}</dd>
      {detail && <dd className="text-sm text-muted-foreground tabular-nums">{detail}</dd>}
    </div>
  );
}

function CitySkeleton() {
  return (
    <div className="space-y-10" aria-hidden>
      <div className="h-16 w-72 animate-pulse rounded-lg bg-muted" />
      <div className="grid gap-4 md:grid-cols-3">
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-44 animate-pulse rounded-xl bg-muted/60" />
        ))}
      </div>
    </div>
  );
}
