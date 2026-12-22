import { connection } from "next/server";
import { TimeAgo } from "@/components/time-ago";
import { UnitControls } from "@/components/weather/unit-controls";
import type { RankedReading } from "@/lib/api/client";
import { distinctName, placeOf, repeatedNames } from "@/lib/cities";
import { formatNumber } from "@/lib/format";
import { thermalColor } from "@/lib/thermal";
import { inProse, temperatureParts, type Units, windParts } from "@/lib/units";
import { getUnits } from "@/lib/units-server";
import { getWeather } from "@/lib/weather";

/**
 * The opening of the page: today's weather in one sentence, then every city on one spectrum, in
 * the units the reader picked.
 */
export async function Conditions() {
  // Request time only: nothing here may be fetched while the app is built (no API is running).
  await connection();
  const [readings, units] = await Promise.all([
    getWeather({ sort: "temperature", order: "desc" }),
    getUnits(),
  ]);
  if (readings.length === 0) return <NoConditions />;

  const name = cityNamer(readings);
  const warmest = readings[0];
  const coldest = readings[readings.length - 1];
  const mostHumid = maxBy(readings, (r) => r.humidity_percent);
  const windiest = maxBy(readings, (r) => r.wind_speed_mps);
  const latest = maxBy(readings, (r) => Date.parse(r.observed_at)).observed_at;

  return (
    <section aria-labelledby="conditions-title" className="space-y-10">
      <div className="flex flex-col-reverse gap-6 sm:flex-row sm:items-start sm:justify-between">
        <div className="max-w-3xl space-y-5">
          <h1
            id="conditions-title"
            className="font-display text-4xl leading-[1.05] font-semibold tracking-[-0.03em] text-balance sm:text-6xl"
          >
            {name(warmest)} is the warmest of {readings.length} cities right now, at{" "}
            {inProse(temperatureParts(warmest, units.temperature))}.
          </h1>
          <p className="max-w-2xl text-lg leading-relaxed text-muted-foreground text-pretty">
            {name(coldest)} is the coldest at{" "}
            {inProse(temperatureParts(coldest, units.temperature))}, {name(mostHumid)} the most
            humid at {formatNumber(mostHumid.humidity_percent, 0)}%, and {name(windiest)} the
            windiest at {inProse(windParts(windiest, units.windSpeed))}. Last observed{" "}
            <TimeAgo iso={latest} />.
          </p>
        </div>
        <UnitControls units={units} className="justify-end self-end sm:self-start" />
      </div>
      <Spectrum readings={readings} units={units} />
    </section>
  );
}

/** Every city as one band of the thermal scale, coldest to warmest. */
function Spectrum({ readings, units }: { readings: RankedReading[]; units: Units }) {
  const name = cityNamer(readings);
  const coldestFirst = [...readings].reverse();
  const coldest = coldestFirst[0];
  const warmest = coldestFirst[coldestFirst.length - 1];

  return (
    <figure className="space-y-3">
      <ol
        className="flex h-14 overflow-hidden rounded-xl"
        aria-label="Cities from coldest to warmest"
      >
        {coldestFirst.map((reading) => (
          <li
            key={reading.city_id}
            className="group relative flex-1"
            style={{
              backgroundColor: thermalColor(reading.temperature_celsius),
            }}
            title={`${name(reading)}: ${temperatureParts(reading, units.temperature).primary}`}
          >
            <span className="sr-only">
              {name(reading)}, {temperatureParts(reading, units.temperature).primary}
            </span>
          </li>
        ))}
      </ol>
      <figcaption className="flex justify-between text-sm text-muted-foreground tabular-nums">
        <span>
          {name(coldest)} {temperatureParts(coldest, units.temperature).primary}
        </span>
        <span>
          {name(warmest)} {temperatureParts(warmest, units.temperature).primary}
        </span>
      </figcaption>
    </figure>
  );
}

function NoConditions() {
  return (
    <section aria-labelledby="conditions-title" className="max-w-3xl space-y-5">
      <h1
        id="conditions-title"
        className="font-display text-4xl leading-[1.05] font-semibold tracking-[-0.03em] text-balance sm:text-6xl"
      >
        No weather collected yet.
      </h1>
      <p className="text-lg leading-relaxed text-muted-foreground">
        Collect the 10 cities from the exercise, or name your own below.
      </p>
    </section>
  );
}

export function ConditionsSkeleton() {
  return (
    <div className="space-y-10" aria-hidden>
      <div className="max-w-3xl space-y-4">
        <div className="h-14 w-full animate-pulse rounded-lg bg-muted sm:h-16" />
        <div className="h-14 w-2/3 animate-pulse rounded-lg bg-muted sm:h-16" />
      </div>
      <div className="h-14 animate-pulse rounded-xl bg-muted" />
    </div>
  );
}

/** Names for prose: a name shown twice gets its region and country, "Springfield (Missouri, …)". */
function cityNamer(readings: RankedReading[]): (reading: RankedReading) => string {
  const repeated = repeatedNames(readings.map(placeOf));
  return (reading) => distinctName(placeOf(reading), repeated);
}

function maxBy<T>(items: T[], value: (item: T) => number): T {
  return items.reduce((best, item) => (value(item) > value(best) ? item : best));
}
