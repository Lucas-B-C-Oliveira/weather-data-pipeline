import { TimeAgo } from "@/components/time-ago";
import type { Run } from "@/lib/api/client";
import { formatDuration } from "@/lib/format";
import { cn } from "@/lib/utils";
import { getRecentRuns } from "@/lib/weather";

const STATUS: Record<Run["status"], { label: string; dot: string }> = {
  succeeded: { label: "Succeeded", dot: "bg-status-succeeded" },
  partial: { label: "Partly collected", dot: "bg-status-partial" },
  failed: { label: "Failed", dot: "bg-status-failed" },
};

/** The latest collections: when they ran, what they brought back and what went wrong. */
export async function RunLog() {
  const runs = await getRecentRuns();

  return (
    <section aria-labelledby="runs-title" className="space-y-5">
      <h2 id="runs-title" className="font-display text-2xl font-semibold tracking-tight">
        Collections
      </h2>
      {runs.length === 0 ? (
        <p className="text-muted-foreground">Each collection shows up here with its outcome.</p>
      ) : (
        <ol className="space-y-px">
          {runs.map((run) => (
            <RunItem key={run.id} run={run} />
          ))}
        </ol>
      )}
    </section>
  );
}

function RunItem({ run }: { run: Run }) {
  const status = STATUS[run.status];
  return (
    <li className="border-t border-border py-3.5 text-sm">
      <div className="flex items-baseline justify-between gap-3">
        <span className="flex items-center gap-2 font-medium">
          <span aria-hidden className={cn("size-2 rounded-full", status.dot)} />
          {status.label}
        </span>
        <span className="text-muted-foreground">
          <TimeAgo iso={run.started_at} />
        </span>
      </div>
      <p className="mt-1 pl-4 text-pretty">{summarizeCities(run.requested_cities)}</p>
      <p className="mt-0.5 pl-4 text-muted-foreground tabular-nums">
        {run.readings_collected} of {run.requested_cities.length} collected in{" "}
        {formatDuration(run.duration_ms)}
      </p>
      {run.failures.length > 0 && (
        <ul className="mt-2 space-y-1 pl-4">
          {run.failures.map((failure) => (
            <li key={failure.city} className="text-muted-foreground">
              <span className="text-foreground">{failure.city}</span>: {failure.reason}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

/** "Lisbon, Tokyo" or "New York, Tokyo, London and 7 more". */
function summarizeCities(cities: string[]): string {
  const SHOWN = 3;
  if (cities.length <= SHOWN) return cities.join(", ");
  return `${cities.slice(0, SHOWN).join(", ")} and ${cities.length - SHOWN} more`;
}

export function RunLogSkeleton() {
  return (
    <div className="space-y-5" aria-hidden>
      <div className="h-8 w-36 animate-pulse rounded-lg bg-muted" />
      {PLACEHOLDER_WIDTHS.map((width) => (
        <div
          key={width}
          className="h-12 animate-pulse rounded-lg bg-muted/60"
          style={{ width: `${width}%` }}
        />
      ))}
    </div>
  );
}

/** Shrinking placeholder rows, echoing a ranking while the data loads. */
const PLACEHOLDER_WIDTHS = [100, 92, 84, 76];
