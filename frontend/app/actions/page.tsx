"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { navLabel } from "@/components/Shell";
import {
  Badge, Button, Card, CopyButton, Empty, ErrorBox, Loading, Notice, PageHeader, Tabs, labelTone, outcomeLabel,
} from "@/components/ui";
import { api } from "@/lib/api";
import {
  ACTION_STATUS_LABEL, ago, compact, date, dueText, isPast, metricSource, postText, sentenceCase, titleCase, vsUsual, writtenBy,
} from "@/lib/format";
import { useApiMutation, useUnsavedWarning } from "@/lib/hooks";
import type { Action, Brief, VideoBrief } from "@/lib/types";

export default function ActionsPage() {
  const id = useSearchParams().get("id");
  return id ? <ActionDetail id={Number(id)} /> : <ActionList />;
}

const TABS = [
  { value: "to_create,ready", label: "To publish" },
  { value: "published", label: "Published" },
  { value: "skipped", label: "Skipped" },
];

function ActionList() {
  const [status, setStatus] = useState("to_create,ready");
  const actions = useQuery({ queryKey: ["actions", status], queryFn: () => api<Action[]>(`/api/actions?status=${status}`) });
  return (
    <>
      <PageHeader
        title={navLabel("/actions/")}
        subtitle="Post drafts for you to publish yourself. After posting, paste the live link so its results are tracked."
      />
      <div className="mb-4"><Tabs value={status} options={TABS} onChange={setStatus} /></div>
      <ErrorBox error={actions.error} />
      <Card>
        {actions.isLoading ? <Loading /> : !actions.data?.length ? (
          <Empty title="Nothing here">
            Open an idea from <Link href="/top/" className="text-accent underline">Top 10 ideas</Link> and choose “Write posts”.
          </Empty>
        ) : (
          <ul className="divide-y divide-line">
            {actions.data.map((a) => (
              <li key={a.id}>
                <Link href={`/actions/?id=${a.id}`} className="flex items-center gap-3 py-3 hover:bg-panel-2/60">
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium">{a.brief?.title || a.idea?.title}</div>
                    <div className="mt-1 flex flex-wrap gap-1.5 text-xs text-ink-3">
                      <Badge>{titleCase(a.platform)}</Badge>
                      <Badge>{sentenceCase(a.format)}</Badge>
                      {a.status !== "published" && (
                        <Badge tone={a.status === "ready" ? "accent" : "neutral"}>{ACTION_STATUS_LABEL[a.status] ?? titleCase(a.status)}</Badge>
                      )}
                      {a.outcome && <Badge tone={labelTone(a.outcome.label)}>{outcomeLabel(a.outcome.label)}</Badge>}
                      {!!a.brief?.warnings.length && (
                        <Badge tone="warn">{a.brief.warnings.length === 1 ? "1 thing to check" : `${a.brief.warnings.length} things to check`}</Badge>
                      )}
                    </div>
                  </div>
                  <div className="shrink-0 text-right text-xs text-ink-3">
                    {a.status === "published"
                      ? <>{compact(a.latest_metric?.views ?? 0)} views<br />{date(a.published_at)}</>
                      : <span className={isPast(a.due_at) && a.status !== "skipped" ? "font-medium text-warn" : undefined}>{dueText(a.due_at)}</span>}
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

const STATUS_NOTE: Record<string, string> = {
  ready: "Marked as ready to post.",
  skipped: "Skipped. You can restore it from the Skipped tab.",
  to_create: "Restored to your list.",
};

function ActionDetail({ id }: { id: number }) {
  const action = useQuery({ queryKey: ["action", id], queryFn: () => api<Action>(`/api/actions/${id}`) });
  const keys = [["action", id], ["actions"], ["overview"]];
  const patch = useApiMutation<{ status: string }>("PATCH", `/api/actions/${id}`, keys);

  if (action.isLoading) return <Loading />;
  if (action.error || !action.data) return <ErrorBox error={action.error ?? new Error("This post draft no longer exists.")} />;
  const a = action.data;
  const b = a.brief;
  const by = writtenBy(b?.generated_by);

  return (
    <>
      <Link href="/actions/" className="text-sm text-ink-3 hover:text-accent">← All posts to publish</Link>
      <div className="mb-6 mt-2 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="break-words text-xl font-semibold tracking-tight">{b?.title || a.idea?.title}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
            <Badge tone="accent">{titleCase(a.platform)} · {sentenceCase(a.format)}</Badge>
            <Badge>{ACTION_STATUS_LABEL[a.status] ?? titleCase(a.status)}</Badge>
            {by && <Badge tone={b?.generated_by === "template" ? "warn" : "neutral"}>{by}</Badge>}
            {a.idea && <Link href={`/ideas/?id=${a.idea.id}`} className="text-ink-3 hover:text-accent">View idea →</Link>}
          </div>
        </div>
        {a.status !== "published" && (
          <div className="flex flex-wrap items-center gap-2">
            {a.status === "to_create" && (
              <Button busy={patch.isPending && patch.variables?.status === "ready"} onClick={() => patch.mutate({ status: "ready" })}
                title="Use this once you have checked the text and made any images or video, so you know the post is ready to go out.">
                Mark ready to post
              </Button>
            )}
            {a.status === "skipped"
              ? <Button busy={patch.isPending} onClick={() => patch.mutate({ status: "to_create" })}>Restore</Button>
              : <Button variant="ghost" busy={patch.isPending && patch.variables?.status === "skipped"} onClick={() => patch.mutate({ status: "skipped" })}>Skip</Button>}
          </div>
        )}
      </div>
      {a.status === "to_create" && (
        <p className="-mt-4 mb-4 text-xs text-ink-3">“Mark ready to post” is just a reminder for you that the text is checked and any images or video are made. Nothing is posted for you.</p>
      )}
      <ErrorBox error={patch.error} />
      {patch.isSuccess && patch.variables && <Notice tone="good">{STATUS_NOTE[patch.variables.status] ?? "Saved."}</Notice>}
      {!!b?.warnings.length && (
        <div className="mb-6 rounded-xl bg-warn-soft p-4 text-sm text-warn">
          <strong>Check before posting:</strong>
          <ul className="mt-1 list-disc pl-5">{b.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </div>
      )}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="min-w-0 space-y-6 lg:col-span-2">{b && <BriefView brief={b} actionId={a.id} />}</div>
        <div className="min-w-0 space-y-6">
          {a.status === "published" ? <Results action={a} /> : <PublishForm action={a} />}
        </div>
      </div>
    </>
  );
}

type Draft = { hook: string; body: string; cta: string; hashtags: string };

const toDraft = (b: Brief): Draft => ({ hook: b.hook, body: b.body, cta: b.cta, hashtags: b.hashtags.join(" ") });
const tagsOf = (s: string) => s.split(/[\s,]+/).map((t) => t.replace(/^#+/, "")).filter(Boolean);

function BriefView({ brief: b, actionId }: { brief: Brief; actionId: number }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Draft>(() => toDraft(b));
  const [savedNote, setSavedNote] = useState(false);
  const save = useApiMutation<object, Brief>("PATCH", `/api/briefs/${b.id}`, [["action", actionId], ["actions"]]);

  // Pick up a refreshed brief from the server unless the owner is in the middle of editing.
  // (Only when the brief itself changes: saving keeps the owner's text on screen while the refresh arrives.)
  const editingRef = useRef(editing);
  editingRef.current = editing;
  useEffect(() => { if (!editingRef.current) setDraft(toDraft(b)); }, [b]);

  const text = postText({ ...draft, hashtags: tagsOf(draft.hashtags) });
  const dirty = JSON.stringify(draft) !== JSON.stringify(toDraft(b));
  useUnsavedWarning(editing && dirty);
  const video = b.video_brief && "scenes" in b.video_brief ? (b.video_brief as VideoBrief) : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    const ok = await save.mutateAsync({ hook: draft.hook, body: draft.body, cta: draft.cta, hashtags: tagsOf(draft.hashtags) })
      .then(() => true, () => false);
    if (!ok) return;
    setEditing(false);
    setSavedNote(true);
  }

  const field = (k: keyof Draft, label: string, rows: number, hint?: string) => (
    <div>
      <label className="label" htmlFor={`brief-${k}`}>{label}</label>
      <textarea id={`brief-${k}`} rows={rows} className="input" value={draft[k]}
        onChange={(e) => { setSavedNote(false); setDraft({ ...draft, [k]: e.target.value }); }} />
      {hint && <p className="mt-1 text-xs text-ink-3">{hint}</p>}
    </div>
  );

  return (
    <>
      <Card
        title="Post text"
        action={
          <div className="flex flex-wrap items-center gap-2">
            {!editing && <Button type="button" variant="ghost" className="px-2 py-1 text-xs" onClick={() => { setSavedNote(false); setEditing(true); }}>Edit text</Button>}
            <CopyButton text={text} label="Copy post" variant="primary" className="px-3 py-1 text-xs" />
          </div>
        }
      >
        {editing ? (
          <form onSubmit={submit} className="space-y-3">
            {field("hook", "Opening line", 2)}
            {field("body", "Main text", 8)}
            {field("cta", "Call to action", 2, b.tracking_url ? "Keep the tracking link in here so visits from this post are counted." : undefined)}
            {field("hashtags", "Hashtags", 1, "Separate with spaces, for example: #ai #automation")}
            <ErrorBox error={save.error} />
            <div className="flex flex-wrap items-center gap-2">
              <Button type="submit" variant="primary" busy={save.isPending} disabled={!dirty}>Save changes</Button>
              <Button type="button" variant="ghost" onClick={() => { setDraft(toDraft(b)); setEditing(false); save.reset(); }}>Cancel</Button>
              {dirty && <span className="text-xs text-ink-3">“Copy post” copies your edited text, even before you save.</span>}
            </div>
          </form>
        ) : (
          <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-relaxed">{text}</pre>
        )}
        {savedNote && <p role="status" className="mt-2 text-sm text-good">Your changes are saved.</p>}
        {b.tracking_url && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-xs text-ink-3">
            <span className="min-w-0 break-all">Tracking link: {b.tracking_url}</span>
            <CopyButton text={b.tracking_url} label="Copy link" />
          </div>
        )}
      </Card>
      {b.carousel_slides.length > 0 && (
        <Card title={`Carousel · ${b.carousel_slides.length} slides`}>
          <ol className="space-y-4">
            {b.carousel_slides.map((s, n) => (
              <li key={n} className="rounded-xl border border-line bg-panel-2/50 p-3.5">
                <div className="text-xs font-semibold text-ink-3">Slide {n + 1}</div>
                <div className="mt-1 font-medium">{s.headline}</div>
                {s.body && <p className="mt-1 text-sm text-ink-2">{s.body}</p>}
                {s.image_prompt && <Prompt text={s.image_prompt} />}
              </li>
            ))}
          </ol>
        </Card>
      )}
      {b.image_prompts.length > 0 && (
        <Card title="Image descriptions" action={<span className="text-xs text-ink-3">Paste into your image tool</span>}>
          <div className="space-y-2">{b.image_prompts.map((p) => <Prompt key={p} text={p} />)}</div>
        </Card>
      )}
      {video && (
        <Card title={`Video plan${video.duration ? ` · ${video.duration}` : ""}`}>
          {video.concept && <p className="text-sm">{video.concept}</p>}
          {video.hook && <p className="mt-2 text-sm"><strong>Opening:</strong> {video.hook}</p>}
          {video.scenes.length > 0 && (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-ink-3">
                  <tr><th className="py-1 pr-3">Time</th><th className="py-1 pr-3">What to show</th><th className="py-1 pr-3">What to say</th><th className="py-1">Text on screen</th></tr>
                </thead>
                <tbody className="divide-y divide-line align-top">
                  {video.scenes.map((s, n) => (
                    <tr key={n}><td className="py-2 pr-3 whitespace-nowrap text-ink-3">{s.time}</td><td className="py-2 pr-3">{s.visual}</td>
                      <td className="py-2 pr-3">{s.voiceover}</td><td className="py-2">{s.on_screen_text}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {video.b_roll.length > 0 && <p className="mt-3 text-sm"><strong>Extra shots:</strong> {video.b_roll.join(" · ")}</p>}
          {video.thumbnail_prompt && <div className="mt-3"><div className="label">Thumbnail description</div><Prompt text={video.thumbnail_prompt} /></div>}
        </Card>
      )}
    </>
  );
}

function Prompt({ text }: { text: string }) {
  return (
    <div className="mt-2 flex items-start gap-2 rounded-md bg-panel-2 p-2 font-mono text-xs">
      <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">{text}</span>
      <CopyButton text={text} />
    </div>
  );
}

const URL_HINT: Record<string, string> = {
  linkedin: "https://www.linkedin.com/feed/update/…",
  instagram: "https://www.instagram.com/p/…",
  youtube: "https://youtu.be/… or https://www.youtube.com/shorts/…",
};

function PublishForm({ action }: { action: Action }) {
  const [url, setUrl] = useState("");
  const publish = useApiMutation<object>("POST", `/api/actions/${action.id}/publish`, [["action", action.id], ["actions"], ["overview"]]);
  async function submit(e: FormEvent) {
    e.preventDefault();
    await publish.mutateAsync({ url: url.trim() }).catch(() => undefined);
  }
  return (
    <Card title="Published it?">
      <form onSubmit={submit} className="space-y-3">
        <p className="text-sm text-ink-3">Post it on {titleCase(action.platform)}, then paste the live link here so its results are tracked.</p>
        <div>
          <label className="label" htmlFor="post-url">Post URL</label>
          <input id="post-url" type="url" required className="input" value={url} onChange={(e) => setUrl(e.target.value)} placeholder={URL_HINT[action.platform]} />
        </div>
        <ErrorBox error={publish.error} />
        <Button type="submit" variant="primary" busy={publish.isPending} className="w-full">Mark as published</Button>
      </form>
    </Card>
  );
}

const METRIC_FIELDS = ["views", "likes", "comments", "shares", "saves", "clicks"] as const;

function Results({ action: a }: { action: Action }) {
  const [form, setForm] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState(false);
  const add = useApiMutation<object>("POST", `/api/actions/${a.id}/metrics`, [["action", a.id], ["actions"], ["overview"]]);
  const m = a.latest_metric;

  async function submit(e: FormEvent) {
    e.preventDefault();
    // Blank fields keep the last saved number instead of resetting it to zero.
    const body = Object.fromEntries(METRIC_FIELDS.map((k) => [
      k, form[k] ? Math.max(0, Math.floor(Number(form[k]))) : (m?.[k] ?? 0),
    ]));
    setSaved(false);
    await add.mutateAsync(body).then(() => { setForm({}); setSaved(true); }).catch(() => undefined);
  }

  return (
    <>
      <Card title="Results for this post">
        <a href={a.published_url} target="_blank" rel="noopener noreferrer" className="block break-all text-sm text-accent hover:underline">{a.published_url}</a>
        <div className="mt-1 text-xs text-ink-3">Published {date(a.published_at)}</div>
        {a.outcome ? (
          <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
            <Badge tone={labelTone(a.outcome.label)}>{outcomeLabel(a.outcome.label)}</Badge>
            <span className="text-ink-3">{vsUsual(a.outcome.ratio)} (compared with {a.outcome.baseline_size} of your posts)</span>
          </div>
        ) : (
          <p className="mt-3 text-xs text-ink-3">A verdict appears 48 hours after posting, once you have 3 or more posts on this platform.</p>
        )}
        {m && (
          <dl className="mt-4 grid grid-cols-3 gap-2 text-center">
            {METRIC_FIELDS.map((k) => (
              <div key={k} className="rounded-md bg-panel-2 p-2">
                <dt className="text-[11px] text-ink-3">{titleCase(k)}</dt>
                <dd className="font-semibold tabular-nums">{compact(m[k])}</dd>
              </div>
            ))}
          </dl>
        )}
        {m && <div className="mt-2 text-[11px] text-ink-3">Last updated {ago(m.captured_at)}, {metricSource(m.source)}</div>}
      </Card>
      <Card title="Enter numbers">
        <form onSubmit={submit} className="space-y-3">
          <p className="text-xs text-ink-3">
            {a.platform === "linkedin"
              ? "LinkedIn numbers are entered by hand. Copy them from the post's statistics."
              : `${titleCase(a.platform)} numbers update automatically once its key is added in Settings. You can also enter them here.`}
          </p>
          <div className="grid grid-cols-2 gap-2">
            {METRIC_FIELDS.map((k) => (
              <div key={k}>
                <label className="label" htmlFor={`m-${k}`}>{titleCase(k)}</label>
                <input id={`m-${k}`} type="number" min={0} inputMode="numeric" className="input" value={form[k] ?? ""}
                  onChange={(e) => { setSaved(false); setForm({ ...form, [k]: e.target.value }); }} placeholder={m ? String(m[k]) : "0"} />
              </div>
            ))}
          </div>
          <ErrorBox error={add.error} />
          {saved && <p role="status" className="text-sm text-good">Numbers saved.</p>}
          <Button type="submit" variant="primary" busy={add.isPending} className="w-full">Save numbers</Button>
        </form>
      </Card>
    </>
  );
}
