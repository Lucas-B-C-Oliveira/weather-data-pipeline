import { Button } from "@/components/ui/button";

/**
 * What a page shows when it fails to render: most often because the Weather API is not answering.
 * "Try again" calls Next.js's `retry()`, which fetches the page's data again and re-renders it;
 * `reset()` would only re-render what failed, without fetching (node_modules/next/dist/docs/app/
 * api-reference/file-conventions/error.md, "retry").
 */
export function ErrorView({ retry }: { retry: () => void }) {
  return (
    <main className="mx-auto flex min-h-dvh max-w-xl flex-col justify-center gap-5 px-5">
      <h1 className="font-display text-4xl font-semibold tracking-tight">
        The weather is out of reach.
      </h1>
      <p className="text-lg text-muted-foreground">
        This page could not be loaded, usually because the Weather API is not answering. Start every
        service with <code>pnpm start</code> (or <code>pnpm dev</code>) at the repository root, then
        try again.
      </p>
      <Button onClick={() => retry()} className="h-11 w-fit rounded-xl px-5">
        Try again
      </Button>
    </main>
  );
}
