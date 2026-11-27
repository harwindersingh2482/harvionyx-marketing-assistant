"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { navLabel } from "@/components/Shell";
import { Badge, Button, Card, Empty, ErrorBox, JobNotice, Loading, Notice, PageHeader, ScoreBar, Tabs } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, titleCase, trendReason } from "@/lib/format";
import { useApiMutation, useRunJob } from "@/lib/hooks";
import { jobStep } from "@/lib/jobs";
import type { Trend } from "@/lib/types";

/** Where a trend was seen, in plain words. */
const TREND_SOURCE: Record<string, string> = {
  google_trends: "Google searches",
  google_news: "News",
  wikipedia: "Wikipedia",
  youtube_trending: "YouTube",
};

export default function TrendsPage() {
  const [hours, setHours] = useState("72");
  const [safe, setSafe] = useState<"all" | "true" | "false">("all");
  const qs = new URLSearchParams({ hours, limit: "200" });
  if (safe !== "all") qs.set("safe", safe);
  const trends = useQuery({ queryKey: ["trends", hours, safe], queryFn: () => api<Trend[]>(`/api/trends?${qs}`) });
  const run = useRunJob();
  const patch = useApiMutation<{ id: number; is_safe: boolean; title?: string }>("PATCH", (b) => `/api/trends/${b.id}`, [["trends"]]);

  return (
    <>
      <PageHeader
        title={navLabel("/trends/")}
        subtitle="What the world is searching for and reading about. Safe trends that fit your niche become ideas."
        action={
          <>
            {run.isPending && <span role="status" className="text-sm text-ink-2">{jobStep("trends")}…</span>}
            <Button variant="primary" busy={run.isPending} onClick={() => run.mutate("trends")}>Scan trends now</Button>
          </>
        }
      />
      <div className="mb-4 flex flex-wrap gap-3">
        <Tabs value={hours} onChange={setHours} options={[{ value: "24", label: "Last day" }, { value: "72", label: "3 days" }, { value: "168", label: "7 days" }]} />
        <Tabs value={safe} onChange={setSafe} options={[{ value: "all", label: "All" }, { value: "true", label: "Safe" }, { value: "false", label: "Blocked" }]} />
      </div>
      <ErrorBox error={trends.error || run.error || patch.error} />
      <JobNotice job={run.variables} run={run.data} link={{ href: "/top/", label: "See the Top 10 ideas" }} />
      {patch.isSuccess && patch.variables && (
        <Notice tone="good">
          {patch.variables.is_safe
            ? `Allowed. “${patch.variables.title ?? "This trend"}” can now be turned into ideas.`
            : `Blocked. “${patch.variables.title ?? "This trend"}” will not be used for ideas.`}
        </Notice>
      )}
      <Card>
        {trends.isLoading ? <Loading /> : !trends.data?.length ? (
          <Empty title="No trends in this time window">Press “Scan trends now”, or choose a longer time window.</Empty>
        ) : (
          <ul className="divide-y divide-line">
            {trends.data.map((t) => {
              const busy = patch.isPending && patch.variables?.id === t.id;
              return (
                <li key={t.id} className="flex flex-wrap items-start gap-4 py-3">
                  <div className="min-w-0 flex-1 basis-60">
                    <div className="break-words font-medium">
                      {t.url ? <a href={t.url} target="_blank" rel="noopener noreferrer" className="hover:text-accent">{t.title}</a> : t.title}
                    </div>
                    {t.description && <p className="mt-0.5 line-clamp-2 text-sm text-ink-3">{t.description}</p>}
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs">
                      {t.sources.map((s) => <Badge key={s}>{TREND_SOURCE[s] ?? titleCase(s)}</Badge>)}
                      <Badge>{t.countries.filter((c) => c !== "GLOBAL").join(", ") || "Worldwide"}</Badge>
                      {t.fused && <Badge tone="accent">Turned into an idea</Badge>}
                      {!t.is_safe && <Badge tone="bad">Blocked: {trendReason(t.safety_reason)}</Badge>}
                      <span className="text-ink-3">seen {ago(t.last_seen)}</span>
                    </div>
                  </div>
                  <div className="w-28">
                    <div className="mb-1 text-right text-xs tabular-nums text-ink-3">Strength {Math.round(t.strength)}/100</div>
                    <ScoreBar value={t.strength} />
                  </div>
                  <Button variant="ghost" className="text-xs" busy={busy} disabled={patch.isPending && !busy}
                    aria-label={`${t.is_safe ? "Block" : "Allow"} ${t.title}`}
                    onClick={() => patch.mutate({ id: t.id, is_safe: !t.is_safe, title: t.title })}>
                    {t.is_safe ? "Block" : "Allow"}
                  </Button>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
      <p className="mt-3 text-xs text-ink-3">
        Ideas made from trends appear in <Link href="/top/" className="text-accent underline">Top 10 ideas</Link>.
      </p>
    </>
  );
}
