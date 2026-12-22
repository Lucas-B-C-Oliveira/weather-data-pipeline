"use client";

import { useEffect, useState } from "react";
import { formatUtcTime, timeAgo } from "@/lib/format";

const MINUTE = 60_000;

/**
 * "6 minutes ago", kept current every minute. The clock is read only in the browser, after
 * hydration, so the server renders the stable "at 13:45 UTC" and the page can be prerendered.
 */
export function TimeAgo({ iso }: { iso: string }) {
  const [now, setNow] = useState<number | null>(null);

  useEffect(() => {
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), MINUTE);
    return () => clearInterval(timer);
  }, []);

  return (
    <time dateTime={iso} title={formatUtcTime(iso)}>
      {now === null ? `at ${formatUtcTime(iso)}` : timeAgo(iso, now)}
    </time>
  );
}
