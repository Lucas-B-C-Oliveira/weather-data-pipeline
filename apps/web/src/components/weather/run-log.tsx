import { CheckIcon, ChevronRightIcon, XIcon } from "lucide-react";
import { connection } from "next/server";
import { TimeAgo } from "@/components/time-ago";
import type { CollectionRun } from "@/lib/api/client";
import { failureOf, fullName, qualifier } from "@/lib/cities";
import { formatDuration, formatUtcTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { getRecentCollectionRuns } from "@/lib/weather";

const STATUS: Record<CollectionRun["status"], { label: string; dot: string }> = {
  succeeded: { label: "Succeeded", dot: "bg-status-succeeded" },
  partial: { label: "Partly collected", dot: "bg-status-partial" },
  failed: { label: "Failed", dot: "bg-status-failed" },
};

/**
 * The latest collections, each one an audit record: open it to see every city it asked for, what
 * came back and why anything failed.
 */
export async function RunLog() {
  await connection();
  const runs = await getRecentCollectionRuns();

  return (
    <section aria-labelledby="runs-title" className="space-y-5">
      <h2 id="runs-title" className="font-display text-2xl font-semibold tracking-tight">
        Collections
      </h2>
      {runs.length === 0 ? (
        <p className="text-muted-foreground">Each collection shows up here with its outcome.</p>
      ) : (
        <ol>
          {runs.map((run) => (
            <RunItem key={run.id} run={run} />
          ))}
        </ol>
      )}
    </section>
  );
}

function RunItem({ run }: { run: CollectionRun }) {
  const status = STATUS[run.status];
  const queries = new Set(run.resolutions.map((r) => r.query));
  // Names that became no place at all ("Xanadu Prime"): they have a failure but no resolution.
  const unresolved = run.failures.filter(
    (f) => !queries.has(f.city) && !run.resolutions.some((r) => fullName(r.city) === f.city),
  );
  // Runs recorded before places were (migration 0004) have names only.
  const namesOnly = run.resolutions.length === 0;
  const failures = new Map(run.failures.map((f) => [f.city, f.reason]));

  return (
    <li className="border-t border-border text-sm">
      {/* Opens by itself when something failed: that is what a reader looks for first. */}
      <details className="group py-3.5" open={run.failures.length > 0}>
        <summary className="cursor-pointer list-none rounded-md outline-ring focus-visible:outline-2 [&::-webkit-details-marker]:hidden">
          <div className="flex items-baseline justify-between gap-3">
            <span className="flex items-center gap-2 font-medium">
              <span aria-hidden className={cn("size-2 rounded-full", status.dot)} />
              {status.label}
            </span>
            <span className="flex items-center gap-1 text-muted-foreground">
              <TimeAgo iso={run.started_at} />
              <ChevronRightIcon
                aria-hidden
                className="size-3.5 transition-transform group-open:rotate-90"
              />
            </span>
          </div>
          <p className="mt-0.5 pl-4 text-muted-foreground tabular-nums">
            {run.readings_collected} of {run.requested_cities.length}{" "}
            {run.requested_cities.length === 1 ? "city" : "cities"} in{" "}
            {formatDuration(run.duration_ms)}
          </p>
        </summary>

        <div className="mt-3 space-y-3 pl-4">
          <ul className="space-y-1.5">
            {run.resolutions.map((resolution) => (
              <CityOutcome
                key={`${resolution.query}|${resolution.city.id}`}
                name={resolution.city.name}
                place={qualifier(resolution.city)}
                reason={failureOf(run, resolution)}
                alternatives={resolution.alternatives.map(qualifier)}
              />
            ))}
            {namesOnly
              ? run.requested_cities.map((city) => (
                  <CityOutcome key={city} name={city} reason={failures.get(city)} />
                ))
              : unresolved.map((failure) => (
                  <CityOutcome key={failure.city} name={failure.city} reason={failure.reason} />
                ))}
          </ul>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <dt>Started</dt>
            <dd className="tabular-nums">{formatUtcTime(run.started_at)}</dd>
            <dt>Collection run</dt>
            <dd className="truncate font-mono" title={run.id}>
              {run.id}
            </dd>
          </dl>
        </div>
      </details>
    </li>
  );
}

/** One requested city: which place it became (and which others it could have been), and whether
 * its weather came back. */
function CityOutcome({
  name,
  place,
  reason,
  alternatives = [],
}: {
  name: string;
  place?: string;
  reason?: string;
  alternatives?: string[];
}) {
  return (
    <li className="flex gap-2">
      {reason ? (
        <XIcon className="mt-0.5 size-3.5 shrink-0 text-status-failed" aria-hidden />
      ) : (
        <CheckIcon className="mt-0.5 size-3.5 shrink-0 text-status-succeeded" aria-hidden />
      )}
      <span>
        <span className="sr-only">{reason ? "Failed: " : "Collected: "}</span>
        {name}
        {place && <span className="text-muted-foreground">, {place}</span>}
        {alternatives.length > 0 && (
          <span className="block text-xs text-muted-foreground">
            Others with this name: {alternatives.join("; ")}
          </span>
        )}
        {reason && <span className="block text-muted-foreground">{reason}</span>}
      </span>
    </li>
  );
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

const PLACEHOLDER_WIDTHS = [100, 92, 84, 76];
