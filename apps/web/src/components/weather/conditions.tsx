import { connection } from "next/server";
import { TimeAgo } from "@/components/time-ago";
import { UnitControls } from "@/components/weather/unit-controls";
import type { RankedReading } from "@/lib/api/client";
import { distinctName, placeOf, repeatedNames } from "@/lib/cities";
import { formatNumber } from "@/lib/format";
import { observedSpan, splitByAge } from "@/lib/freshness";
import { thermalColor } from "@/lib/thermal";
import { inProse, temperatureParts, type Units, windParts } from "@/lib/units";
import { getUnits } from "@/lib/units-server";
import { getWeather } from "@/lib/weather";

/**
 * The opening of the page: the weather in one sentence, then the cities on one spectrum, in the
 * units the reader picked.
 *
 * Cities are collected at different times, so the summary speaks only of readings from the last
 * 3 hours, and says how old they are; older ones are counted, not compared as if current.
 */
export async function Conditions() {
  // Request time only: nothing here may be fetched while the app is built (no API is running).
  await connection();
  const [all, units] = await Promise.all([
    getWeather({ sort: "temperature", order: "desc", recent: false }),
    getUnits(),
  ]);
  if (all.length === 0) return <NoConditions />;
  const { recent, older } = splitByAge(all);
  if (recent.length === 0) return <NoRecentConditions readings={all} />;

  const name = cityNamer(recent);
  const warmest = recent[0];
  const coldest = recent[recent.length - 1];
  const mostHumid = maxBy(recent, (r) => r.humidity_percent);
  const windiest = maxBy(recent, (r) => r.wind_speed_mps);
  const { newest, oldest } = observedSpan(recent);

  return (
    <section aria-labelledby="conditions-title" className="space-y-10">
      <div className="flex flex-col-reverse gap-6 sm:flex-row sm:items-start sm:justify-between">
        <div className="max-w-3xl space-y-5">
          <h1
            id="conditions-title"
            className="font-display text-4xl leading-[1.05] font-semibold tracking-[-0.03em] text-balance sm:text-6xl"
          >
            {recent.length === 1
              ? `${name(warmest)} is the only city observed in the last 3 hours, at `
              : `${name(warmest)} was the warmest of the ${recent.length} cities observed in the last 3 hours, at `}
            {inProse(temperatureParts(warmest, units.temperature))}.
          </h1>
          <p className="max-w-2xl text-lg leading-relaxed text-muted-foreground text-pretty">
            {recent.length > 1 && (
              <>
                {name(coldest)} was the coldest at{" "}
                {inProse(temperatureParts(coldest, units.temperature))}, {name(mostHumid)} the most
                humid at {formatNumber(mostHumid.humidity_percent, 0)}%, and {name(windiest)} the
                windiest at {inProse(windParts(windiest, units.windSpeed))}.{" "}
              </>
            )}
            {newest === oldest ? (
              <>
                Observed <TimeAgo iso={newest} />.
              </>
            ) : (
              <>
                Observed between <TimeAgo iso={oldest} /> and <TimeAgo iso={newest} />.
              </>
            )}
            {older.length > 0 && (
              <>
                {" "}
                {older.length} more {older.length === 1 ? "city has" : "cities have"} older
                readings, left out here: collect again to compare{" "}
                {older.length === 1 ? "it" : "them"}.
              </>
            )}
          </p>
        </div>
        <UnitControls units={units} className="justify-end self-end sm:self-start" />
      </div>
      <Spectrum readings={recent} units={units} />
    </section>
  );
}

/** Every reading is older than 3 hours: nothing is said as if it were current. */
function NoRecentConditions({ readings }: { readings: RankedReading[] }) {
  const { newest } = observedSpan(readings);
  return (
    <section aria-labelledby="conditions-title" className="max-w-3xl space-y-5">
      <h1
        id="conditions-title"
        className="font-display text-4xl leading-[1.05] font-semibold tracking-[-0.03em] text-balance sm:text-6xl"
      >
        No city was observed in the last 3 hours.
      </h1>
      <p className="text-lg leading-relaxed text-muted-foreground">
        The {readings.length} cities below were last observed <TimeAgo iso={newest} /> or earlier.
        Collect again for current weather.
      </p>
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
