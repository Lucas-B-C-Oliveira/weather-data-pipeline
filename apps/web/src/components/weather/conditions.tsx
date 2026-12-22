import { cookies } from "next/headers";
import { TimeAgo } from "@/components/time-ago";
import { UnitToggle } from "@/components/weather/unit-toggle";
import type { RankedReading } from "@/lib/api/client";
import { formatNumber } from "@/lib/format";
import { thermalColor } from "@/lib/thermal";
import {
  formatTemperature,
  formatWind,
  parseUnitSystem,
  UNIT_COOKIE,
  type UnitSystem,
} from "@/lib/units";
import { getWeather } from "@/lib/weather";

/**
 * The opening of the page: today's weather in one sentence, then every city on one spectrum.
 * It speaks the units picked with the °C/°F toggle; the ranking below always shows both.
 */
export async function Conditions() {
  const [readings, units] = await Promise.all([
    getWeather({ sort: "temperature", order: "desc" }),
    cookies().then((jar) => parseUnitSystem(jar.get(UNIT_COOKIE)?.value)),
  ]);
  if (readings.length === 0) return <NoConditions />;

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
            {warmest.city} is the warmest of {readings.length} cities right now, at{" "}
            {formatTemperature(warmest, units)}.
          </h1>
          <p className="max-w-2xl text-lg leading-relaxed text-muted-foreground text-pretty">
            {coldest.city} is the coldest at {formatTemperature(coldest, units)}, {mostHumid.city}{" "}
            the most humid at {formatNumber(mostHumid.humidity_percent, 0)}%, and {windiest.city}{" "}
            the windiest at {formatWind(windiest, units)}. Last observed <TimeAgo iso={latest} />.
          </p>
        </div>
        <UnitToggle units={units} className="self-end sm:self-start" />
      </div>
      <Spectrum readings={readings} units={units} />
    </section>
  );
}

/** Every city as one band of the thermal scale, coldest to warmest. */
function Spectrum({ readings, units }: { readings: RankedReading[]; units: UnitSystem }) {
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
            key={reading.city}
            className="group relative flex-1"
            style={{
              backgroundColor: thermalColor(reading.temperature_celsius),
            }}
            title={`${reading.city}: ${formatTemperature(reading, units)}`}
          >
            <span className="sr-only">
              {reading.city}, {formatTemperature(reading, units)}
            </span>
          </li>
        ))}
      </ol>
      <figcaption className="flex justify-between text-sm text-muted-foreground tabular-nums">
        <span>
          {coldest.city} {formatTemperature(coldest, units)}
        </span>
        <span>
          {warmest.city} {formatTemperature(warmest, units)}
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

function maxBy<T>(items: T[], value: (item: T) => number): T {
  return items.reduce((best, item) => (value(item) > value(best) ? item : best));
}
