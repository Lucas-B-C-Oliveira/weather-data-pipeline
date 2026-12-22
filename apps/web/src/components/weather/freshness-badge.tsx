"use client";

import { useEffect, useState } from "react";
import { formatUtcTime, timeAgo } from "@/lib/format";
import { FRESHNESS_LABELS, type Freshness, freshness } from "@/lib/freshness";
import { cn } from "@/lib/utils";

const DOT: Record<Freshness, string> = {
  fresh: "bg-status-succeeded",
  ageing: "bg-status-partial",
  stale: "bg-status-failed",
};

const MINUTE = 60_000;

/**
 * How old a reading is, as a coloured dot and "12 min ago", kept current every minute. The clock
 * is read only in the browser, so the server renders the stable "15:15 UTC".
 */
export function FreshnessBadge({ observedAt }: { observedAt: string }) {
  const [now, setNow] = useState<number | null>(null);

  useEffect(() => {
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), MINUTE);
    return () => clearInterval(timer);
  }, []);

  const state = now === null ? null : freshness(observedAt, now);
  return (
    <span className="inline-flex items-center justify-end gap-2">
      <span
        aria-hidden
        className={cn("size-1.5 shrink-0 rounded-full", state ? DOT[state] : "bg-muted")}
      />
      <time
        dateTime={observedAt}
        title={`Observed at ${formatUtcTime(observedAt)}${state ? `. ${FRESHNESS_LABELS[state]}` : ""}`}
      >
        {now === null ? formatUtcTime(observedAt) : timeAgo(observedAt, now)}
      </time>
      {state && <span className="sr-only">{FRESHNESS_LABELS[state]}</span>}
    </span>
  );
}
