import { setUnits } from "@/app/actions";
import { UNIT_SYSTEMS, type UnitSystem } from "@/lib/units";
import { cn } from "@/lib/utils";

/**
 * °C or °F for the summary. A form with two buttons, so it works before the page's JavaScript
 * loads; the choice is kept in a cookie, so the page is rendered in it from the first byte.
 */
export function UnitToggle({ units, className }: { units: UnitSystem; className?: string }) {
  return (
    <form action={setUnits} className={className}>
      <fieldset className="flex rounded-lg bg-secondary p-1 text-sm">
        <legend className="sr-only">Units of the summary</legend>
        {(Object.keys(UNIT_SYSTEMS) as UnitSystem[]).map((system) => (
          <button
            key={system}
            type="submit"
            name="units"
            value={system}
            aria-pressed={system === units}
            title={UNIT_SYSTEMS[system].title}
            className={cn(
              "rounded-md px-3 py-1.5 text-muted-foreground tabular-nums transition-colors hover:text-foreground",
              "aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm",
            )}
          >
            {UNIT_SYSTEMS[system].label}
          </button>
        ))}
      </fieldset>
    </form>
  );
}
