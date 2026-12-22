import { Suspense } from "react";
import { PageShell } from "@/components/page-shell";
import { CollectForm } from "@/components/weather/collect-form";
import { Conditions, ConditionsSkeleton } from "@/components/weather/conditions";
import { RankingSkeleton, RankingTable } from "@/components/weather/ranking";
import { RunLog, RunLogSkeleton } from "@/components/weather/run-log";
import { parseCollected, parseRanking } from "@/lib/ranking";

export default function Home({ searchParams }: PageProps<"/">) {
  return (
    <PageShell>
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
    </PageShell>
  );
}

async function RankingFromUrl({ searchParams }: Pick<PageProps<"/">, "searchParams">) {
  const params = await searchParams;
  return <RankingTable ranking={parseRanking(params)} collected={parseCollected(params)} />;
}
