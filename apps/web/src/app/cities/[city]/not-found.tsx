import Link from "next/link";
import { PageShell } from "@/components/page-shell";

/** A city with no stored reading: it was never collected. */
export default function CityNotFound() {
  return (
    <PageShell>
      <section className="max-w-2xl space-y-5">
        <h1 className="font-display text-4xl font-semibold tracking-tight">
          No readings for this city yet.
        </h1>
        <p className="text-lg text-muted-foreground">
          Collect it from the{" "}
          <Link href="/" className="underline underline-offset-4 hover:text-foreground">
            home page
          </Link>{" "}
          and its history starts here.
        </p>
      </section>
    </PageShell>
  );
}
