"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import PasswordCard from "@/components/PasswordCard";
import { navLabel, versionText } from "@/components/Shell";
import { Badge, Button, Card, ErrorBox, JobNotice, Loading, PageHeader } from "@/components/ui";
import { api, friendlyError } from "@/lib/api";
import { ago, everyLabel, JOB_STATUS_LABEL, titleCase } from "@/lib/format";
import { useApiMutation, useRunJob, useUnsavedWarning } from "@/lib/hooks";
import { JOB_NAME, jobStep, lastRunNote, removeKeyPrompt } from "@/lib/jobs";
import { isDirty, toForm, toPayload, type FormState } from "@/lib/profile";
import { PLATFORMS, type JobInfo, type Me, type Profile, type SystemStatus } from "@/lib/types";

const WEIGHT_LABELS: Record<string, string> = {
  relevance: "Fit with your niche",
  search_demand: "Search demand",
  engagement: "Engagement",
  commercial: "Buying intent",
  freshness: "Freshness",
  evergreen: "Stays useful over time",
  past_performance: "How similar posts did",
};

export default function SettingsPage() {
  const welcome = useSearchParams().get("welcome");
  return (
    <>
      <PageHeader title={navLabel("/settings/")} subtitle="Your brand, what the assistant watches, and your API keys." />
      {welcome && (
        <div className="mb-6 rounded-xl border border-accent/30 bg-accent-soft p-4 text-sm">
          <strong>Welcome!</strong> Three quick steps to your first ideas:
          <ol className="mt-1 list-decimal space-y-0.5 pl-5">
            <li>Check your brand details below and add your website.</li>
            <li>Press “Save profile”.</li>
            <li>Go to <Link href="/" className="font-medium text-accent underline">Home</Link> and press “Find new ideas now”.</li>
          </ol>
        </div>
      )}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="min-w-0 lg:col-span-2"><ProfileForm /></div>
        <div className="min-w-0 space-y-6">
          <StatusCard />
          <PlanCard />
          <PasswordCard />
        </div>
      </div>
      <div className="mt-6"><KeysCard /></div>
      <div className="mt-6"><JobsCard /></div>
    </>
  );
}

type KeyItem = {
  name: string; label: string; group: string; help: string; secret: boolean;
  set: boolean; source: "app" | "system" | "other" | null; preview?: string;
};
type KeysPayload = { path: string; items: KeyItem[] };

function KeysCard() {
  const keys = useQuery({ queryKey: ["keys"], queryFn: () => api<KeysPayload>("/api/system/keys"), retry: false });
  const save = useApiMutation<{ values: Record<string, string> }, KeysPayload>("PUT", "/api/system/keys", [["keys"], ["status"]]);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState("");
  const changed = Object.values(draft).some((v) => v.trim() !== "");
  useUnsavedWarning(changed);

  if (keys.error) {
    return <Card title="API keys"><p id="api-keys" className="text-sm text-ink-3">{friendlyError(keys.error)}</p></Card>;
  }
  if (!keys.data) return <Card title="API keys"><Loading /></Card>;

  const groups = [...new Set(keys.data.items.map((i) => i.group))];

  async function submit(values: Record<string, string>, note: string) {
    setSaved("");
    await save.mutateAsync({ values }).then(() => {
      setDraft({});
      setSaved(note);
    }).catch(() => undefined);
  }

  return (
    <Card title={<span id="api-keys">API keys</span>}>
      <p className="mb-4 text-sm text-ink-2">
        Paste your keys here. They are saved only on this computer and used straight away. Every key is optional:
        without any, the app still works with free news and trends and writes basic drafts.
        Saved keys are never shown again in full.
      </p>
      <form onSubmit={(e) => { e.preventDefault(); void submit(draft, "Saved. Connections updated."); }} className="space-y-5">
        {groups.map((g) => (
          <fieldset key={g}>
            <legend className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-3">{g}</legend>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {keys.data.items.filter((i) => i.group === g).map((i) => (
                <div key={i.name} className="min-w-0">
                  <div className="flex items-center justify-between gap-2">
                    <label className="label" htmlFor={`key-${i.name}`}>{i.label}</label>
                    {i.source === "system" ? <Badge>set on this PC</Badge> : i.set ? <Badge tone="good">saved</Badge> : null}
                  </div>
                  <div className="flex gap-2">
                    <input
                      id={`key-${i.name}`} className="input font-mono" autoComplete="off" spellCheck={false}
                      type={i.secret ? "password" : "text"} disabled={i.source === "system"}
                      placeholder={i.preview ?? "not set"} value={draft[i.name] ?? ""}
                      onChange={(e) => { setSaved(""); setDraft({ ...draft, [i.name]: e.target.value }); }}
                    />
                    {i.source === "app" && (
                      <Button type="button" variant="danger" aria-label={`Remove ${i.label}`} disabled={save.isPending}
                        onClick={() => {
                          if (window.confirm(removeKeyPrompt(i.label))) void submit({ [i.name]: "" }, `${i.label} removed.`);
                        }}>
                        Remove
                      </Button>
                    )}
                  </div>
                  <p className="mt-1 text-xs text-ink-3">{i.help}</p>
                </div>
              ))}
            </div>
          </fieldset>
        ))}
        <ErrorBox error={save.error} />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" busy={save.isPending} disabled={!changed}>Save keys</Button>
          {saved && <span role="status" className="text-sm text-good">{saved}</span>}
          {changed && !saved && <span className="text-xs text-warn">Not saved yet</span>}
        </div>
        <p className="min-w-0 break-all text-xs text-ink-3">Stored in {keys.data.path}</p>
      </form>
    </Card>
  );
}

function ProfileForm() {
  const profile = useQuery({ queryKey: ["profile"], queryFn: () => api<Profile>("/api/profile") });
  const save = useApiMutation<object, Profile>("PUT", "/api/profile", [["profile"]]);
  const qc = useQueryClient();
  const [form, setForm] = useState<FormState | null>(null);
  const [saved, setSaved] = useState(false);
  const dirty = isDirty(form, profile.data);
  useUnsavedWarning(dirty);

  useEffect(() => {
    if (profile.data && !form) setForm(toForm(profile.data));
  }, [profile.data, form]);

  if (!form) return profile.error ? <ErrorBox error={profile.error} /> : <Loading />;
  const set = (k: keyof FormState) => (e: { target: { value: string } }) => { setSaved(false); setForm({ ...form, [k]: e.target.value }); };
  const defaults = profile.data?.default_weights ?? {};

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    const p = await save.mutateAsync(toPayload(form)).catch(() => null);
    if (!p) return;
    // Store the saved profile right away, so the form never looks "not saved" while it reloads.
    qc.setQueryData(["profile"], p);
    setForm(toForm(p));
    setSaved(true);
  }

  const text = (k: keyof FormState, label: string, placeholder = "", hint?: string) => (
    <div className="min-w-0">
      <label className="label" htmlFor={`p-${k}`}>{label}</label>
      <input id={`p-${k}`} className="input" value={form[k] as string} onChange={set(k)} placeholder={placeholder} />
      {hint && <p className="mt-1 text-xs text-ink-3">{hint}</p>}
    </div>
  );
  const area = (k: keyof FormState, label: string, placeholder = "", hint?: string) => (
    <div className="min-w-0">
      <label className="label" htmlFor={`p-${k}`}>{label}</label>
      <textarea id={`p-${k}`} rows={3} className="input" value={form[k] as string} onChange={set(k)} placeholder={placeholder} />
      {hint && <p className="mt-1 text-xs text-ink-3">{hint}</p>}
    </div>
  );

  return (
    <Card title="Brand profile">
      <form onSubmit={submit} className="space-y-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {text("brand_name", "Brand name", "Harvionyx")}
          {text("website_url", "Website", "https://harvionyx.com",
            "Recommended. Each post gets a link to it that counts visitors, and it helps find competitors.")}
        </div>
        {text("niche", "Niche", "AI automation for small businesses", "One line about what your business does. The most important field.")}
        {text("keywords", "Keywords", "AI agents, automation, no-code", "Separate with commas. Used for news, trends and finding competitors.")}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {area("offerings", "What you sell", "Courses, consulting, a software tool…")}
          {area("audience", "Audience", "Founders and operators worldwide…")}
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {text("tone", "Tone of voice", "Clear, practical, friendly")}
          {text("avoid_topics", "Topics to avoid", "politics, tragedies", "Trends about these are never used.")}
        </div>
        {text("target_countries", "Countries", "GLOBAL", "GLOBAL for worldwide, or 2-letter codes like US, GB, IN, AE. Posts are always in English.")}
        <fieldset>
          <legend className="label">Platforms you post on</legend>
          <div className="flex flex-wrap gap-4 text-sm">
            {PLATFORMS.map((p) => (
              <label key={p} className="flex items-center gap-1.5">
                <input type="checkbox" checked={form.platforms.includes(p)} onChange={(e) => {
                  setSaved(false);
                  setForm({ ...form, platforms: e.target.checked ? [...form.platforms, p] : form.platforms.filter((x) => x !== p) });
                }} />
                {titleCase(p)}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {text("own_youtube_channel", "Your YouTube channel", "@yourchannel")}
          {text("own_instagram_username", "Your Instagram", "yourbrand")}
        </div>
        <p className="-mt-1 text-xs leading-relaxed text-ink-3">
          Your own posts and their numbers are fetched automatically twice a day once each account is connected
          in API keys below. YouTube needs a YouTube key and your channel name here. Instagram needs a Business or
          Creator account with a Meta token. LinkedIn works for company pages only, not personal profiles.
        </p>
        {area("rss_feeds", "Extra news feeds (RSS)", "https://example.com/feed.xml", "One web address per line. Google News for your keywords is included automatically.")}
        <details className="rounded-xl border border-line bg-panel-2/50 p-3.5">
          <summary className="cursor-pointer text-sm font-medium">How ideas are ranked (advanced)</summary>
          <p className="mt-2 text-xs text-ink-3">
            How much each factor counts in an idea&apos;s score out of 100. Higher means more important, 0 means ignore it.
            Leave a box empty to use the standard value.
          </p>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {Object.keys(WEIGHT_LABELS).map((k) => (
              <div key={k} className="min-w-0">
                <label className="label" htmlFor={`w-${k}`}>{WEIGHT_LABELS[k]}</label>
                <input id={`w-${k}`} type="number" step="0.05" min="0" className="input" value={form.weights[k] ?? ""}
                  placeholder={defaults[k] !== undefined ? `standard: ${defaults[k]}` : ""}
                  onChange={(e) => { setSaved(false); setForm({ ...form, weights: { ...form.weights, [k]: e.target.value } }); }} />
              </div>
            ))}
          </div>
        </details>
        <ErrorBox error={save.error} />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" busy={save.isPending}>Save profile</Button>
          {saved && !dirty && <span role="status" className="text-sm text-good">Saved</span>}
          {dirty && <span className="text-xs text-warn">You have changes that are not saved yet</span>}
        </div>
      </form>
    </Card>
  );
}

const CONNECTOR_LABEL: Record<string, string> = {
  news_trends: "News and Google Trends",
  youtube: "YouTube",
  instagram: "Instagram",
  linkedin: "LinkedIn",
  web_search: "Web search (for finding competitors)",
};

function StatusCard() {
  const status = useQuery({ queryKey: ["status"], queryFn: () => api<SystemStatus>("/api/system/status") });
  const s = status.data;
  return (
    <Card title="Connections">
      <ErrorBox error={status.error} />
      {!s ? (status.isLoading ? <Loading /> : null) : (
        <ul className="space-y-2 text-sm">
          <li className="flex items-center justify-between gap-2">
            <span>AI writer</span>
            {s.llm.available ? <Badge tone="good">connected</Badge> : <Badge tone="warn">basic drafts (no key)</Badge>}
          </li>
          {Object.entries(s.connectors).map(([k, v]) => (
            <li key={k} className="flex items-center justify-between gap-2">
              <span>{CONNECTOR_LABEL[k] ?? titleCase(k)}</span>
              {v.mode === "demo" ? <Badge tone="warn">sample data</Badge> : v.configured ? <Badge tone="good">connected</Badge> : <Badge>no key</Badge>}
            </li>
          ))}
          <li className="flex items-center justify-between gap-2">
            <span>Automatic updates</span>
            <Badge tone={s.scheduler ? "good" : "neutral"}>{s.scheduler ? "on" : "off"}</Badge>
          </li>
          {s.version && (
            <li className="flex items-center justify-between gap-2 border-t border-line pt-2 text-xs text-ink-3">
              <span>App</span>
              <span data-testid="settings-version">{versionText(s.version)}</span>
            </li>
          )}
        </ul>
      )}
      <p className="mt-3 text-xs text-ink-3">Add keys in the <a href="#api-keys" className="text-accent underline">API keys</a> section below to connect more sources.</p>
    </Card>
  );
}

function PlanCard() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/auth/me") });
  const w = me.data?.workspace;
  return (
    <Card title="Plan">
      {!w ? (me.isLoading ? <Loading /> : <ErrorBox error={me.error} />) : (
        <>
          <div className="flex items-center justify-between"><span className="font-medium">{w.plan_name}</span><Badge tone="good">all features</Badge></div>
          <ul className="mt-2 space-y-1 text-xs text-ink-3">
            {Object.entries(w.limits).map(([k, v]) => <li key={k}>{titleCase(k)}: {v}</li>)}
          </ul>
        </>
      )}
    </Card>
  );
}

function JobsCard() {
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: () => api<{ jobs: JobInfo[] }>("/api/jobs"), refetchInterval: 15_000 });
  const run = useRunJob();
  return (
    <Card title="Automatic updates">
      <p className="mb-3 text-sm text-ink-3">
        These run on their own while the app is open. Press “Run now” to do one straight away.
      </p>
      {run.isPending && run.variables && <p role="status" className="mb-3 text-sm text-ink-2">{jobStep(run.variables)}…</p>}
      <ErrorBox error={jobs.error || run.error} />
      <JobNotice job={run.variables} run={run.data} />
      {!jobs.data ? (jobs.isLoading ? <Loading /> : null) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-ink-3">
              <tr><th className="py-1 font-medium">What</th><th className="font-medium">How often</th><th className="font-medium">Last run</th><th className="font-medium">Result</th><th /></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {jobs.data.jobs.map((j) => {
                const note = lastRunNote(j);
                return (
                  <tr key={j.name} className="align-top">
                    <td className="py-2 pr-3">{JOB_NAME[j.name] ?? j.label}</td>
                    <td className="py-2 pr-3 text-ink-3">{everyLabel(j.every_hours)}</td>
                    <td className="py-2 pr-3 whitespace-nowrap text-ink-3">{j.last_run ? ago(j.last_run.finished_at ?? j.last_run.started_at) : "never"}</td>
                    <td className="py-2 pr-3">
                      {j.last_run ? (
                        <>
                          <Badge tone={j.last_run.status === "success" ? "good" : j.last_run.status === "failed" ? "bad" : "neutral"}>
                            {JOB_STATUS_LABEL[j.last_run.status] ?? titleCase(j.last_run.status)}
                          </Badge>
                          {note && <p className="mt-1 max-w-xs text-xs text-ink-3">{note}</p>}
                        </>
                      ) : <span className="text-ink-3">–</span>}
                    </td>
                    <td className="py-2 text-right">
                      <Button variant="ghost" className="text-xs" busy={run.isPending && run.variables === j.name} disabled={run.isPending}
                        onClick={() => run.mutate(j.name)}>Run now</Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
