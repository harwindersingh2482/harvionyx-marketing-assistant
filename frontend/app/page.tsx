"use client";

import { useQuery } from "@tanstack/react-query";
import { CircleCheck, Eye, Lightbulb, Send, Sparkles, Trophy, Users } from "lucide-react";
import Link from "next/link";

import { IdeaRow } from "@/components/IdeaRow";
import { navLabel } from "@/components/Shell";
import { StartHere } from "@/components/StartHere";
import { Button, Card, CardLink, Empty, ErrorBox, Loading, Notice, PageHeader, PlatformBadge, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { compact, pct, titleCase } from "@/lib/format";
import { useDiscover } from "@/lib/hooks";
import type { Action, Idea, Overview, Profile } from "@/lib/types";

export default function Dashboard() {
  const overview = useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/api/analytics/overview") });
  const top = useQuery({ queryKey: ["top"], queryFn: () => api<Idea[]>("/api/ideas/top") });
  const pending = useQuery({ queryKey: ["actions", "to_create,ready"], queryFn: () => api<Action[]>("/api/actions?status=to_create,ready") });
  const profile = useQuery({ queryKey: ["profile"], queryFn: () => api<Profile>("/api/profile") });
  const discover = useDiscover();

  const o = overview.data;
  const noNiche = !!profile.data && !profile.data.niche?.trim();

  return (
    <>
      <PageHeader
        eyebrow="Today"
        title={navLabel("/")}
        subtitle="What to post next, what is waiting for you, and how your posts did."
        action={
          <>
            {discover.busy && <span role="status" className="text-sm text-ink-2">{discover.step}</span>}
            {noNiche && !discover.busy && <span className="text-xs text-ink-3">Fill in your niche in Settings first</span>}
            <Button variant="primary" busy={discover.busy} disabled={noNiche || !profile.data}
              onClick={() => void discover.start({ findCompetitors: !o?.competitors.length })}>
              {!discover.busy && <Sparkles aria-hidden size={15} />}
              Find new ideas now
            </Button>
          </>
        }
      />
      {discover.outcome && (
        <Notice tone={discover.outcome.tone} onDismiss={discover.dismiss}>
          {discover.outcome.text}
          {discover.outcome.ideas > 0 && <> <Link href="/top/" className="font-medium underline">See the Top 10 ideas</Link></>}
        </Notice>
      )}
      <div className="mb-4 space-y-2 empty:hidden">
        <ErrorBox error={overview.error || top.error || pending.error || profile.error} />
      </div>
      <StartHere profile={profile.data} />
      {!o ? (overview.isLoading ? <Loading /> : null) : (
        <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Stat label="To publish" value={(o.actions.to_create ?? 0) + (o.actions.ready ?? 0)} hint="Post drafts waiting for you" icon={Send} />
          <Stat label="Published posts" value={o.totals.published} hint={`${o.outcomes.worked ?? 0} worked · ${o.outcomes.flop ?? 0} flopped`} icon={CircleCheck} tone="good" />
          <Stat label="Total views" value={compact(o.totals.views)} hint={`${compact(o.totals.engagement)} likes, comments and shares`} icon={Eye} tone="neutral" />
          <Stat label="Open ideas" value={(o.ideas.new ?? 0) + (o.ideas.scored ?? 0)} hint={`${o.ideas.in_progress ?? 0} with post drafts`} icon={Lightbulb} tone="warn" />
        </div>
      )}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Top ideas right now" icon={Trophy} action={<CardLink href="/top/">See all 10</CardLink>}>
          {top.isLoading ? <Loading /> : !top.data?.length ? (
            <Empty title="No ideas yet">
              Click “Find new ideas now” to scan world news and trends. Add YouTube or Instagram keys in Settings for more.
            </Empty>
          ) : (
            <ul className="space-y-0.5">
              {top.data.slice(0, 5).map((i, n) => <IdeaRow key={i.id} idea={i} rank={n + 1} />)}
            </ul>
          )}
        </Card>
        <div className="min-w-0 space-y-6">
          <Card title="Waiting for you" icon={Send} action={<CardLink href="/actions/">Open</CardLink>}>
            {pending.isLoading ? <Loading /> : !pending.data?.length ? (
              <p className="text-sm text-ink-3">
                Nothing to publish. <Link href="/top/" className="text-accent underline">Pick a top idea</Link> and write posts for it.
              </p>
            ) : (
              <ul className="-mx-2 space-y-0.5">
                {pending.data.slice(0, 6).map((a) => (
                  <li key={a.id}>
                    <Link href={`/actions/?id=${a.id}`} className="flex items-center justify-between gap-2 rounded-lg px-2 py-2 text-sm transition-colors hover:bg-panel-2 hover:text-accent">
                      <span className="min-w-0 truncate">{a.brief?.title || a.idea?.title}</span>
                      <PlatformBadge platform={a.platform}>{titleCase(a.platform)}</PlatformBadge>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title="Competitor growth" icon={Users} action={<CardLink href="/competitors/">All</CardLink>}>
            {!o ? (overview.isLoading ? <Loading /> : null) : !o.competitors.length ? (
              <p className="text-sm text-ink-3">No competitors yet. “Find new ideas now” looks for them the first time.</p>
            ) : (
              <ul className="space-y-2.5 text-sm">
                {o.competitors.slice(0, 6).map((c) => {
                  const g = c.growth.instagram ?? c.growth.youtube;
                  return (
                    <li key={c.id} className="flex items-center justify-between gap-2">
                      <span className="min-w-0 truncate font-medium">{c.name}</span>
                      <span className="shrink-0 text-xs tabular-nums text-ink-3">
                        {g ? `${compact(g.followers)} followers · ${pct(g.weekly_growth_pct)} this week` : "–"}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
