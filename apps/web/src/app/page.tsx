import { Suspense } from "react";
import { SiteHeader } from "@/components/site-header";
import { CollectForm } from "@/components/weather/collect-form";
import { Conditions, ConditionsSkeleton } from "@/components/weather/conditions";
import { RankingSkeleton, RankingTable } from "@/components/weather/ranking";
import { RunLog, RunLogSkeleton } from "@/components/weather/run-log";
import { parseCollected, parseRanking } from "@/lib/ranking";

export default function Home({ searchParams }: PageProps<"/">) {
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-14 px-5 py-6 sm:px-8 sm:py-8">
      <SiteHeader />
      <main className="flex flex-col gap-14 pt-6 sm:pt-12">
        <Suspense fallback={<ConditionsSkeleton />}>
          <Conditions />
        </Suspense>
        <CollectForm />
        <div className="grid grid-cols-[minmax(0,1fr)] gap-14 lg:grid-cols-[minmax(0,1fr)_18rem]">
          <Suspense fallback={<RankingSkeleton />}>
            <RankingFromUrl searchParams={searchParams} />
          </Suspense>
          <Suspense fallback={<RunLogSkeleton />}>
            <RunLog />
          </Suspense>
        </div>
      </main>
      <footer className="border-t border-border pt-6 text-sm text-muted-foreground">
        Weather data by{" "}
        <a
          href="https://open-meteo.com"
          className="underline underline-offset-4 hover:text-foreground"
        >
          Open-Meteo
        </a>
        , refreshed every 15 minutes at the source.
      </footer>
    </div>
  );
}

async function RankingFromUrl({ searchParams }: Pick<PageProps<"/">, "searchParams">) {
  const params = await searchParams;
  return <RankingTable ranking={parseRanking(params)} collected={parseCollected(params)} />;
}
