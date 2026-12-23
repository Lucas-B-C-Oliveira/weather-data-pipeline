import Link from "next/link";
import { PageShell } from "@/components/page-shell";

/**
 * Any address with nothing behind it, answered `404`. An unknown city lands here too: the proxy
 * (src/proxy.ts) sends it here so it gets a real `404`, which a city page's own check, run after
 * its shell has streamed, could not give.
 */
export default function NotFound() {
  return (
    <PageShell>
      <section className="max-w-2xl space-y-5">
        <h1 className="font-display text-4xl font-semibold tracking-tight">Nothing here.</h1>
        <p className="text-lg text-muted-foreground">
          A city has a page once it has been collected. Collect it from the{" "}
          <Link href="/" className="underline underline-offset-4 hover:text-foreground">
            home page
          </Link>{" "}
          and its history starts here.
        </p>
      </section>
    </PageShell>
  );
}
