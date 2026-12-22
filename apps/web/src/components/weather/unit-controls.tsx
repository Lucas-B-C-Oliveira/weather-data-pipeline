import { setUnits } from "@/app/actions";
import {
  TEMPERATURE_UNITS,
  type TemperatureUnit,
  UNIT_COOKIES,
  type Units,
  WIND_SPEED_UNITS,
  type WindSpeedUnit,
} from "@/lib/units";
import { cn } from "@/lib/utils";

/**
 * Two choices, temperature and wind: one unit or both. They apply everywhere: the summary, the
 * tables, the charts and the CSV. A form, so it works before the page's JavaScript loads; the
 * choice is kept in cookies, so every page renders in it from the first byte.
 */
export function UnitControls({ units, className }: { units: Units; className?: string }) {
  return (
    // `max-w-full` lets the two choices wrap onto two lines on a phone instead of widening the page.
    <form action={setUnits} className={cn("flex max-w-full flex-wrap gap-2", className)}>
      <Choice
        legend="Temperature unit"
        name={UNIT_COOKIES.temperature}
        options={TEMPERATURE_UNITS}
        current={units.temperature}
      />
      <Choice
        legend="Wind speed unit"
        name={UNIT_COOKIES.windSpeed}
        options={WIND_SPEED_UNITS}
        current={units.windSpeed}
      />
    </form>
  );
}

function Choice<T extends TemperatureUnit | WindSpeedUnit>({
  legend,
  name,
  options,
  current,
}: {
  legend: string;
  name: string;
  options: Record<T, string>;
  current: T;
}) {
  return (
    <fieldset className="flex rounded-lg bg-secondary p-1 text-sm">
      <legend className="sr-only">{legend}</legend>
      {(Object.keys(options) as T[]).map((value) => (
        <button
          key={value}
          type="submit"
          name={name}
          value={value}
          aria-pressed={value === current}
          className={cn(
            "rounded-md px-2.5 py-1.5 whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground",
            "aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm",
          )}
        >
          {options[value]}
        </button>
      ))}
    </fieldset>
  );
}
