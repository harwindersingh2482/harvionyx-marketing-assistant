"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { IdeaRow } from "@/components/IdeaRow";
import { navLabel } from "@/components/Shell";
import { Badge, Button, Card, Empty, ErrorBox, Loading, Notice, PageHeader, ScoreBar, Tabs, labelTone, outcomeLabel } from "@/components/ui";
import { api } from "@/lib/api";
import {
  ACTION_STATUS_LABEL, date, expiresText, IDEA_STATUS_LABEL, isPast, scoredBy, sentenceCase, SOURCE_LABEL, titleCase, vsUsual,
} from "@/lib/format";
import { useApiMutation } from "@/lib/hooks";
import { FORMATS, PLATFORMS, type Action, type Idea, type Platform } from "@/lib/types";

export default function IdeasPage() {
  const id = useSearchParams().get("id");
  return id ? <IdeaDetail id={Number(id)} /> : <IdeaList />;
}

const STATUS_TABS = [
  { value: "new,scored", label: "Open" },
  { value: "in_progress", label: "Post drafts made" },
  { value: "published", label: "Published" },
  { value: "rejected,expired,duplicate", label: "Archived" },
];

function IdeaList() {
  const [status, setStatus] = useState("new,scored");
  const [source, setSource] = useState("");
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);
  const params = new URLSearchParams({ limit: "100", status });
  if (source) params.set("source", source);
  if (q.trim()) params.set("q", q.trim());
  const ideas = useQuery({
    queryKey: ["ideas", status, source, q],
    queryFn: () => api<{ total: number; items: Idea[] }>(`/api/ideas?${params}`),
  });

  return (
    <>
      <PageHeader
        title={navLabel("/ideas/")}
        subtitle="Every idea the assistant found or you added, highest score first (out of 100)."
        action={<Button variant="primary" onClick={() => setAdding(!adding)}>{adding ? "Close" : "Add an idea"}</Button>}
      />
      {adding && <AddIdea onDone={() => setAdding(false)} />}
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Tabs value={status} options={STATUS_TABS} onChange={setStatus} />
        <select aria-label="Source" className="input w-auto" value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">All sources</option>
          {Object.entries(SOURCE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <input aria-label="Search ideas" className="input w-full sm:w-56" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
        {ideas.data && <span className="text-sm text-ink-3">{ideas.data.total} ideas</span>}
      </div>
      <ErrorBox error={ideas.error} />
      <Card>
        {ideas.isLoading ? <Loading /> : !ideas.data?.items.length ? (
          <Empty title="No ideas here">
            Press “Find new ideas now” on <Link href="/" className="text-accent underline">Home</Link>, or add your own idea.
          </Empty>
        ) : (
          <ul className="divide-y divide-line">{ideas.data.items.map((i) => <IdeaRow key={i.id} idea={i} />)}</ul>
        )}
      </Card>
    </>
  );
}

function AddIdea({ onDone }: { onDone: () => void }) {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [platforms, setPlatforms] = useState<Platform[]>([]);
  const create = useApiMutation<object, Idea>("POST", "/api/ideas", [["ideas"], ["top"]]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const idea = await create.mutateAsync({ title, description, target_platforms: platforms });
    onDone();
    router.push(`/ideas/?id=${idea.id}`);
  }

  return (
    <Card className="mb-6" title="Add your own idea">
      <form onSubmit={submit} className="space-y-3">
        <div>
          <label className="label" htmlFor="idea-title">Idea</label>
          <input id="idea-title" required minLength={3} className="input" value={title} onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. 5 lessons from launching our AI onboarding bot" />
        </div>
        <div>
          <label className="label" htmlFor="idea-desc">Notes (optional)</label>
          <textarea id="idea-desc" rows={3} className="input" value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <PlatformPicker value={platforms} onChange={setPlatforms} />
        <p className="text-xs text-ink-3">The assistant scores it straight away and checks how similar past posts did.</p>
        <ErrorBox error={create.error} />
        <Button type="submit" variant="primary" busy={create.isPending}>Add and score</Button>
      </form>
    </Card>
  );
}

function PlatformPicker({ value, onChange }: { value: Platform[]; onChange: (v: Platform[]) => void }) {
  return (
    <fieldset className="flex flex-wrap gap-3 text-sm">
      <legend className="label">Platforms</legend>
      {PLATFORMS.map((p) => (
        <label key={p} className="flex items-center gap-1.5">
          <input type="checkbox" checked={value.includes(p)}
            onChange={(e) => onChange(e.target.checked ? [...value, p] : value.filter((x) => x !== p))} />
          {titleCase(p)}
        </label>
      ))}
    </fieldset>
  );
}

const SCORE_LABELS: Record<string, string> = {
  relevance: "Fit with your niche",
  search_demand: "Search demand",
  engagement: "Engagement signal",
  commercial: "Commercial intent",
  freshness: "Freshness",
  evergreen: "Evergreen value",
  past_performance: "Similar past posts",
};

function IdeaDetail({ id }: { id: number }) {
  const router = useRouter();
  const idea = useQuery({ queryKey: ["idea", id], queryFn: () => api<Idea>(`/api/ideas/${id}`) });
  const patch = useApiMutation<{ status: string }>("PATCH", `/api/ideas/${id}`, [["idea", id], ["ideas"], ["top"]]);

  if (idea.isLoading) return <Loading />;
  if (idea.error || !idea.data) return <ErrorBox error={idea.error ?? new Error("Idea not found")} />;
  const i = idea.data;
  const by = scoredBy(i.scored_by);
  const why = whyText(i.ai_summary, i.description);

  return (
    <>
      <Link href="/ideas/" className="text-sm text-ink-3 hover:text-accent">← All ideas</Link>
      <div className="mb-6 mt-2 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="break-words text-xl font-semibold tracking-tight">{i.title}</h1>
          <div className="mt-2 flex flex-wrap gap-1.5 text-xs">
            <Badge tone="accent">{SOURCE_LABEL[i.source] ?? i.source}</Badge>
            <Badge>{IDEA_STATUS_LABEL[i.status] ?? titleCase(i.status)}</Badge>
            {by && <Badge>{by}</Badge>}
            {i.expires_at && <Badge tone={isPast(i.expires_at) ? "warn" : "neutral"}>{expiresText(i.expires_at)}</Badge>}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="text-right">
            <div className="text-3xl font-semibold tabular-nums">{Math.round(i.priority_score)}<span className="text-base font-normal text-ink-3">/100</span></div>
            <div className="text-xs text-ink-3">score</div>
          </div>
          {i.status !== "rejected" ? (
            <Button variant="danger" busy={patch.isPending} onClick={() => patch.mutate({ status: "rejected" })}>Reject</Button>
          ) : (
            <Button busy={patch.isPending} onClick={() => patch.mutate({ status: "scored" })}>Restore</Button>
          )}
        </div>
      </div>
      <ErrorBox error={patch.error} />
      {patch.isSuccess && patch.variables && (
        <Notice tone="good">{patch.variables.status === "rejected" ? "Idea rejected. It moved to the Archived tab." : "Idea restored."}</Notice>
      )}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="min-w-0 space-y-6 lg:col-span-2">
          <Card title="Why this idea">
            {why.map((t, n) => <p key={n} className={n ? "mt-2 text-sm text-ink-2" : "text-sm"}>{t}</p>)}
            {i.source_url && (
              <a href={i.source_url} target="_blank" rel="noopener noreferrer" className="mt-2 inline-block text-sm text-accent hover:underline">
                Source ↗
              </a>
            )}
            {i.trend && (
              <p className="mt-3 rounded-lg bg-panel-2 p-3 text-sm">
                Built on the world trend <strong>{i.trend.title}</strong> ({i.trend.countries.join(", ") || "global"}).
              </p>
            )}
            {i.angles.length > 0 && (
              <>
                <h3 className="mt-4 text-xs font-semibold uppercase tracking-wide text-ink-3">Angles</h3>
                <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">{i.angles.map((a) => <li key={a}>{a}</li>)}</ul>
              </>
            )}
          </Card>
          <CreateBriefs idea={i} onCreated={(list) => router.push(list.length === 1 ? `/actions/?id=${list[0].id}` : "/actions/")} />
          {!!i.actions?.length && (
            <Card title="Posts from this idea">
              <ul className="space-y-2 text-sm">
                {i.actions.map((a) => (
                  <li key={a.id} className="flex flex-wrap items-center justify-between gap-2">
                    <Link href={`/actions/?id=${a.id}`} className="hover:text-accent">{titleCase(a.platform)} · {sentenceCase(a.format)}</Link>
                    <Badge tone={a.status === "published" ? "good" : "neutral"}>{ACTION_STATUS_LABEL[a.status] ?? titleCase(a.status)}</Badge>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
        <div className="min-w-0 space-y-6">
          <Card title="Score breakdown">
            <ul className="space-y-3">
              {Object.entries(SCORE_LABELS).map(([k, label]) => (
                <li key={k}>
                  <div className="mb-1 flex justify-between text-xs"><span>{label}</span><span className="tabular-nums">{Math.round(i.scores[k] ?? 0)}/100</span></div>
                  <ScoreBar value={i.scores[k] ?? 0} />
                </li>
              ))}
            </ul>
          </Card>
          <Card title="How similar posts did">
            {!i.past_evidence.length ? (
              <p className="text-sm text-ink-3">No similar published posts yet. The score treats this as neutral.</p>
            ) : (
              <ul className="space-y-3 text-sm">
                {i.past_evidence.map((e) => (
                  <li key={e.action_id}>
                    <div className="flex items-center justify-between gap-2">
                      <Badge tone={labelTone(e.label)}>{outcomeLabel(e.label) || titleCase(e.label)}</Badge>
                      <span className="text-xs text-ink-3">{Math.round(e.similarity * 100)}% similar</span>
                    </div>
                    <a href={e.published_url} target="_blank" rel="noopener noreferrer" className="mt-1 block break-words hover:text-accent">{e.title}</a>
                    <div className="text-xs text-ink-3">
                      {titleCase(e.platform)} · {vsUsual(e.ratio)} · {date(e.published_at)}
                      {e.repeat && <span className="ml-1 text-warn">· almost the same post</span>}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}

/** The summary often repeats the start of the description: show that text once. */
function whyText(aiSummary: string | null | undefined, description: string | null | undefined): string[] {
  const summary = (aiSummary || "").trim();
  const desc = (description || "").trim();
  if (!summary || !desc) return [summary, desc].filter(Boolean);
  const a = summary.slice(0, 100).toLowerCase();
  const b = desc.slice(0, 100).toLowerCase();
  const n = Math.min(a.length, b.length, 60);
  if (a.slice(0, n) === b.slice(0, n)) return [summary.length >= desc.length ? summary : desc];
  return [summary, desc];
}

function CreateBriefs({ idea, onCreated }: { idea: Idea; onCreated: (a: Action[]) => void }) {
  const initial = Object.fromEntries(
    PLATFORMS.map((p) => [p, idea.target_platforms.includes(p) ? FORMATS[p][0] : ""]),
  ) as Record<Platform, string>;
  const [targets, setTargets] = useState(initial);
  const create = useApiMutation<object, { actions: Action[] }>("POST", `/api/ideas/${idea.id}/briefs`,
    [["idea", idea.id], ["actions"], ["ideas"], ["top"], ["overview"]]);
  const chosen = PLATFORMS.filter((p) => targets[p]).map((p) => ({ platform: p, format: targets[p] }));
  const blocked = ["rejected", "duplicate"].includes(idea.status);

  return (
    <Card title="Write posts">
      <p className="mb-3 text-sm text-ink-3">
        Pick platforms and formats. Each one becomes a post draft with the text, image descriptions and, for video, a shot plan.
        Nothing is posted for you.
      </p>
      <div className="grid gap-3 sm:grid-cols-3">
        {PLATFORMS.map((p) => (
          <div key={p}>
            <label className="label" htmlFor={`fmt-${p}`}>{titleCase(p)}</label>
            <select id={`fmt-${p}`} className="input" value={targets[p]} onChange={(e) => setTargets({ ...targets, [p]: e.target.value })}>
              <option value="">Skip</option>
              {FORMATS[p].map((f) => <option key={f} value={f}>{sentenceCase(f)}</option>)}
            </select>
          </div>
        ))}
      </div>
      <div className="mt-3"><ErrorBox error={create.error} /></div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Button variant="primary" busy={create.isPending} disabled={!chosen.length || blocked}
          onClick={async () => {
            const res = await create.mutateAsync({ targets: chosen }).catch(() => null);
            if (res?.actions.length) onCreated(res.actions);
          }}>
          {create.isPending ? "Writing posts…" : chosen.length ? `Write ${chosen.length} post${chosen.length === 1 ? "" : "s"}` : "Write posts"}
        </Button>
        {blocked && <span className="text-xs text-ink-3">Restore this idea to write posts.</span>}
        {!blocked && !chosen.length && <span className="text-xs text-ink-3">Choose at least one platform.</span>}
      </div>
    </Card>
  );
}
