"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { navLabel } from "@/components/Shell";
import { Badge, Button, Card, Empty, ErrorBox, JobNotice, Loading, Notice, PageHeader, Tabs } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, compact, date, pct, titleCase } from "@/lib/format";
import { useApiMutation, useRunJob } from "@/lib/hooks";
import { jobStep } from "@/lib/jobs";
import type { Competitor, CompetitorPost } from "@/lib/types";

const TIERS = ["direct", "big", "adjacent"];

/** Competitor types in the owner's words. */
const TIER_LABEL: Record<string, string> = { direct: "Direct rival", big: "Big player", adjacent: "Related business" };
const TIER_HINT = "Direct rival: sells much the same as you. Big player: a well-known name in your field. Related business: a nearby niche worth watching.";
const tierLabel = (t: string) => TIER_LABEL[t] ?? titleCase(t);

export default function CompetitorsPage() {
  const id = useSearchParams().get("id");
  return id ? <CompetitorDetail id={Number(id)} /> : <CompetitorList />;
}

function CompetitorList() {
  const [status, setStatus] = useState("active");
  const [adding, setAdding] = useState(false);
  const comps = useQuery({ queryKey: ["competitors", status], queryFn: () => api<Competitor[]>(`/api/competitors?status=${status}`) });
  const run = useRunJob();

  return (
    <>
      <PageHeader
        title={navLabel("/competitors/")}
        subtitle="Found automatically from your niche and website, plus any you add. Followers and stand-out posts are checked daily."
        action={
          <div className="flex flex-wrap items-center gap-2">
            {run.isPending && run.variables && <span role="status" className="text-sm text-ink-2">{jobStep(run.variables)}…</span>}
            <Button busy={run.isPending && run.variables === "competitor_discovery"} onClick={() => run.mutate("competitor_discovery")}>Find competitors</Button>
            <Button busy={run.isPending && run.variables === "competitor_monitor"} onClick={() => run.mutate("competitor_monitor")}>Check growth</Button>
            <Button variant="primary" onClick={() => setAdding(!adding)}>{adding ? "Close" : "Add manually"}</Button>
          </div>
        }
      />
      {adding && <AddCompetitor onDone={() => setAdding(false)} />}
      <div className="mb-4">
        <Tabs value={status} onChange={setStatus} options={[{ value: "active", label: "Tracking" }, { value: "ignored", label: "Ignored" }, { value: "all", label: "All" }]} />
      </div>
      <ErrorBox error={comps.error || run.error} />
      <JobNotice job={run.variables} run={run.data} />
      {comps.isLoading ? <Loading /> : !comps.data?.length ? (
        <Empty title={status === "active" ? "No competitors yet" : "Nothing here"}>
          {status === "active"
            ? <>Fill in your niche in <Link href="/settings/" className="text-accent underline">Settings</Link>, then press “Find competitors”, or add one by hand.</>
            : "Competitors you stop tracking appear here."}
        </Empty>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {comps.data.map((c) => (
            <Link key={c.id} href={`/competitors/?id=${c.id}`} className="block rounded-2xl border border-line bg-panel p-5 shadow-card transition hover:-translate-y-0.5 hover:border-accent-line hover:shadow-pop">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="truncate font-semibold">{c.name}</div>
                  <div className="truncate text-xs text-ink-3">{c.website?.replace(/^https?:\/\//, "") || "no website"}</div>
                </div>
                <Badge tone={c.tier === "big" ? "accent" : "neutral"}>{tierLabel(c.tier)}</Badge>
              </div>
              <div className="mt-3 grid grid-cols-2 gap-2 text-sm">
                {(["instagram", "youtube"] as const).map((p) => {
                  const g = c.growth[p];
                  return (
                    <div key={p} className="rounded-md bg-panel-2 p-2">
                      <div className="text-[11px] text-ink-3">{titleCase(p)}</div>
                      {g ? (
                        <div className="tabular-nums">
                          {compact(g.followers)}{" "}
                          <span className={g.weekly_growth_pct && g.weekly_growth_pct > 0 ? "text-good" : "text-ink-3"}>{pct(g.weekly_growth_pct)}</span>
                        </div>
                      ) : <div className="text-ink-3">–</div>}
                    </div>
                  );
                })}
              </div>
              <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-3">
                <span>{c.posts} posts</span>
                <span className={c.breakouts ? "text-accent" : ""}>{c.breakouts} stand-out {c.breakouts === 1 ? "post" : "posts"}</span>
                <span>{c.source === "manual" ? "added by you" : "found automatically"}</span>
              </div>
            </Link>
          ))}
        </div>
      )}
    </>
  );
}

function AddCompetitor({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState({ name: "", website: "", instagram: "", youtube: "", linkedin_url: "", tier: "direct" });
  const add = useApiMutation<typeof form>("POST", "/api/competitors", [["competitors"]]);
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    await add.mutateAsync(form);
    onDone();
  }

  return (
    <Card className="mb-6" title="Add a competitor">
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <div><label className="label" htmlFor="c-name">Name</label><input id="c-name" required className="input" value={form.name} onChange={set("name")} /></div>
        <div><label className="label" htmlFor="c-web">Website</label><input id="c-web" className="input" value={form.website} onChange={set("website")} placeholder="rival.com" /></div>
        <div><label className="label" htmlFor="c-ig">Instagram</label><input id="c-ig" className="input" value={form.instagram} onChange={set("instagram")} placeholder="@handle" /></div>
        <div><label className="label" htmlFor="c-yt">YouTube</label><input id="c-yt" className="input" value={form.youtube} onChange={set("youtube")} placeholder="@channel or UC… id" /></div>
        <div><label className="label" htmlFor="c-li">LinkedIn page (for reference)</label><input id="c-li" className="input" value={form.linkedin_url} onChange={set("linkedin_url")} /></div>
        <div>
          <label className="label" htmlFor="c-tier">Type</label>
          <select id="c-tier" className="input" value={form.tier} onChange={set("tier")}>
            {TIERS.map((t) => <option key={t} value={t}>{tierLabel(t)}</option>)}
          </select>
          <p className="mt-1 text-xs text-ink-3">{TIER_HINT}</p>
        </div>
        <p className="text-xs text-ink-3 sm:col-span-2">Only the website is needed: missing social links are read from it. Instagram stats need a Business or Creator account.</p>
        <div className="sm:col-span-2"><ErrorBox error={add.error} /></div>
        <div className="sm:col-span-2"><Button type="submit" variant="primary" busy={add.isPending}>Add competitor</Button></div>
      </form>
    </Card>
  );
}

function CompetitorDetail({ id }: { id: number }) {
  const comps = useQuery({ queryKey: ["competitors", "all"], queryFn: () => api<Competitor[]>("/api/competitors?status=all") });
  const posts = useQuery({ queryKey: ["competitor-posts", id], queryFn: () => api<CompetitorPost[]>(`/api/competitors/${id}/posts`) });
  const patch = useApiMutation<{ tier?: string; status?: string }>("PATCH", `/api/competitors/${id}`, [["competitors"]]);
  const c = comps.data?.find((x) => x.id === id);

  if (comps.isLoading) return <Loading />;
  if (!c) return <ErrorBox error={comps.error ?? new Error("Competitor not found")} />;

  return (
    <>
      <Link href="/competitors/" className="text-sm text-ink-3 hover:text-accent">← All competitors</Link>
      <div className="mb-6 mt-2 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="break-words text-xl font-semibold">{c.name}</h1>
          <div className="mt-1 flex flex-wrap gap-3 text-sm text-ink-3">
            {c.website && <a className="hover:text-accent" href={c.website} target="_blank" rel="noopener noreferrer">Website ↗</a>}
            {c.instagram_username && <a className="hover:text-accent" href={`https://www.instagram.com/${c.instagram_username}/`} target="_blank" rel="noopener noreferrer">Instagram ↗</a>}
            {(c.youtube_handle || c.youtube_channel_id) && (
              <a className="hover:text-accent" target="_blank" rel="noopener noreferrer"
                href={c.youtube_channel_id ? `https://www.youtube.com/channel/${c.youtube_channel_id}` : `https://www.youtube.com/${c.youtube_handle}`}>YouTube ↗</a>
            )}
            {c.linkedin_url && <a className="hover:text-accent" href={c.linkedin_url} target="_blank" rel="noopener noreferrer">LinkedIn ↗</a>}
            <span>checked {ago(c.last_checked_at)}</span>
          </div>
          {c.reason && <p className="mt-2 max-w-2xl text-sm">{c.reason}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Type" title={TIER_HINT} className="input w-auto" value={c.tier} disabled={patch.isPending}
            onChange={(e) => patch.mutate({ tier: e.target.value })}>
            {TIERS.map((t) => <option key={t} value={t}>{tierLabel(t)}</option>)}
          </select>
          <Button variant={c.status === "active" ? "danger" : "secondary"} busy={patch.isPending && !!patch.variables?.status}
            onClick={() => patch.mutate({ status: c.status === "active" ? "ignored" : "active" })}>
            {c.status === "active" ? "Stop tracking" : "Track again"}
          </Button>
        </div>
      </div>
      <ErrorBox error={patch.error || posts.error} />
      {patch.isSuccess && patch.variables && (
        <Notice tone="good">
          {patch.variables.tier ? `Saved. ${c.name} is now marked as “${tierLabel(patch.variables.tier)}”.`
            : patch.variables.status === "ignored" ? `Stopped tracking ${c.name}. It is in the Ignored tab.` : `Tracking ${c.name} again.`}
        </Notice>
      )}
      <Card title="Recent posts" action={<span className="text-xs text-ink-3">Stand-out posts get at least 2× their usual views</span>}>
        {posts.isLoading ? <Loading /> : !posts.data?.length ? <Empty title="No posts found yet">Press “Check growth” on the competitors list.</Empty> : (
          <ul className="divide-y divide-line">
            {posts.data.map((p) => (
              <li key={p.id} className="flex items-start gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <a href={p.url} target="_blank" rel="noopener noreferrer" className="break-words font-medium hover:text-accent">{p.title || "(no caption)"}</a>
                  <div className="mt-1 flex flex-wrap gap-1.5 text-xs text-ink-3">
                    <Badge>{titleCase(p.platform)}</Badge>
                    {p.media_type && <Badge>{titleCase(p.media_type.toLowerCase())}</Badge>}
                    {p.is_breakout && <Badge tone="accent">Stand-out: {p.breakout_ratio.toFixed(1)}× their usual</Badge>}
                    <span>{date(p.published_at)}</span>
                  </div>
                  {p.analysis && <p className="mt-1 text-sm text-ink-2">{p.analysis}</p>}
                </div>
                <div className="shrink-0 text-right text-xs tabular-nums text-ink-3">
                  {compact(p.views)} views<br />{compact(p.likes)} likes
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
