"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { navLabel } from "@/components/Shell";
import { Badge, Button, Card, Empty, ErrorBox, JobNotice, Loading, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, titleCase, vsUsual } from "@/lib/format";
import { useRunJob } from "@/lib/hooks";
import { jobStep } from "@/lib/jobs";
import type { Learning } from "@/lib/types";

/** What a learning is about, in plain words ("format" -> "Post type"). */
const DIMENSION_LABEL: Record<string, string> = {
  platform_format: "Platform and post type",
  platform: "Platform",
  format: "Post type",
  source: "Where the idea came from",
  topic: "Topic",
};

function sureness(c: number): string {
  return c >= 0.75 ? "fairly sure" : c >= 0.5 ? "likely" : "early sign";
}

export default function LearningsPage() {
  const learnings = useQuery({ queryKey: ["learnings"], queryFn: () => api<Learning[]>("/api/learnings") });
  const run = useRunJob();
  const rows = learnings.data ?? [];
  const wins = rows.filter((l) => l.polarity > 0);
  const flops = rows.filter((l) => l.polarity < 0);
  const noWins = !learnings.isLoading && wins.length === 0;

  return (
    <>
      <PageHeader
        title={navLabel("/learnings/")}
        subtitle="Patterns from your own results. They steer how ideas are ranked, how posts are written, and new idea suggestions."
        action={
          <div className="flex flex-wrap items-center gap-2">
            {run.isPending && run.variables && <span role="status" className="text-sm text-ink-2">{jobStep(run.variables)}…</span>}
            <Button busy={run.isPending && run.variables === "learning"} disabled={run.isPending} onClick={() => run.mutate("learning")}>
              Update what worked
            </Button>
            <Button variant="primary" busy={run.isPending && run.variables === "learning_ideas"} disabled={run.isPending || noWins}
              title={noWins ? "Needs at least one post that worked" : undefined}
              onClick={() => run.mutate("learning_ideas")}>
              Suggest ideas from wins
            </Button>
            {noWins && <span className="text-xs text-ink-3">Needs at least one post that worked</span>}
          </div>
        }
      />
      <ErrorBox error={learnings.error || run.error} />
      <JobNotice job={run.variables} run={run.data}
        link={run.variables === "learning_ideas" ? { href: "/ideas/", label: "See all ideas" } : undefined} />
      {learnings.isLoading ? <Loading /> : !rows.length ? (
        <Empty title="Nothing learned yet">
          Patterns appear once at least two published posts of the same kind have numbers that are more than 48 hours old.
          Keep publishing and <Link href="/actions/" className="text-accent underline">entering results</Link>. Expect useful
          patterns after a few weeks.
        </Empty>
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <LearningList title="What works" rows={wins} tone="good" />
          <LearningList title="What flops" rows={flops} tone="bad" />
          {rows.length > wins.length + flops.length && (
            <LearningList title="About average" rows={rows.filter((l) => l.polarity === 0)} tone="neutral" />
          )}
        </div>
      )}
    </>
  );
}

function LearningList({ title, rows, tone }: { title: string; rows: Learning[]; tone: "good" | "bad" | "neutral" }) {
  return (
    <Card title={title}>
      {!rows.length ? <p className="text-sm text-ink-3">None yet.</p> : (
        <ul className="space-y-4">
          {rows.map((l) => (
            <li key={l.id}>
              <div className="flex items-start justify-between gap-2">
                <p className="min-w-0 break-words text-sm font-medium">{l.statement}</p>
                <span className="shrink-0"><Badge tone={tone}>{vsUsual(l.avg_ratio)}</Badge></span>
              </div>
              {l.explanation && <p className="mt-1 text-sm text-ink-2">{l.explanation}</p>}
              <div className="mt-1 text-xs text-ink-3">
                {DIMENSION_LABEL[l.dimension] ?? titleCase(l.dimension)} · based on {l.evidence_count} {l.evidence_count === 1 ? "post" : "posts"} · {sureness(l.confidence)} · updated {ago(l.updated_at)}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
