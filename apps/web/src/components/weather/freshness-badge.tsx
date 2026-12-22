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
 * How old a reading is, as a coloured dot and "12 min ago", kept current every minute. The server
 * renders the API's verdict (`freshness`) and the stable "15:15 UTC"; the browser's clock takes
 * over once the page runs, so the badge ages while it stays open.
 */
export function FreshnessBadge({
  observedAt,
  freshness: served,
}: {
  observedAt: string;
  freshness: Freshness;
}) {
  const [now, setNow] = useState<number | null>(null);

  useEffect(() => {
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), MINUTE);
    return () => clearInterval(timer);
  }, []);

  const state = now === null ? served : freshness(observedAt, now);
  return (
    <span className="inline-flex items-center justify-end gap-2">
      <span aria-hidden className={cn("size-1.5 shrink-0 rounded-full", DOT[state])} />
      <time
        dateTime={observedAt}
        title={`Observed at ${formatUtcTime(observedAt)}. ${FRESHNESS_LABELS[state]}`}
      >
        {now === null ? formatUtcTime(observedAt) : timeAgo(observedAt, now)}
      </time>
      {/* Stale is said in words, not only by the dot's colour: it changes what the numbers mean. */}
      {state === "stale" ? (
        <span className="text-status-failed">stale</span>
      ) : (
        <span className="sr-only">{FRESHNESS_LABELS[state]}</span>
      )}
    </span>
  );
}
