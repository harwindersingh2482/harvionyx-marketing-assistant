"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { IdeaRow } from "@/components/IdeaRow";
import { navLabel } from "@/components/Shell";
import { Button, Card, Empty, ErrorBox, JobNotice, Loading, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { useRunJob } from "@/lib/hooks";
import type { Idea } from "@/lib/types";

export default function TopPage() {
  const top = useQuery({ queryKey: ["top"], queryFn: () => api<Idea[]>("/api/ideas/top") });
  const run = useRunJob();
  return (
    <>
      <PageHeader
        title={navLabel("/top/")}
        subtitle="Ranked out of 100 by fit with your niche, demand, engagement, buying intent, freshness and how similar posts did before."
        action={
          <>
            {run.isPending && <span role="status" className="text-sm text-ink-2">Ranking ideas…</span>}
            <Button busy={run.isPending} onClick={() => run.mutate("score")}>Update ranking</Button>
          </>
        }
      />
      <ErrorBox error={top.error || run.error} />
      <JobNotice job={run.variables} run={run.data} />
      <Card>
        {top.isLoading ? <Loading /> : !top.data?.length ? (
          <Empty title="No ideas yet">
            Press “Find new ideas now” on <Link href="/" className="text-accent underline">Home</Link> to find your first ideas.
          </Empty>
        ) : (
          <ol className="divide-y divide-line">{top.data.map((i, n) => <IdeaRow key={i.id} idea={i} rank={n + 1} />)}</ol>
        )}
      </Card>
    </>
  );
}
