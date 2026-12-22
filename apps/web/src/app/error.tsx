"use client";

import { Button } from "@/components/ui/button";

/** Shown when the Weather API cannot be reached. */
export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <main className="mx-auto flex min-h-dvh max-w-xl flex-col justify-center gap-5 px-5">
      <h1 className="font-display text-4xl font-semibold tracking-tight">
        The weather is out of reach.
      </h1>
      <p className="text-lg text-muted-foreground">
        The Weather API is not answering. Start every service with <code>pnpm dev</code> at the
        repository root, then try again.
      </p>
      <Button onClick={reset} className="h-11 w-fit rounded-xl px-5">
        Try again
      </Button>
    </main>
  );
}
