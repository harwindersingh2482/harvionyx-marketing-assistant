"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { navLabel } from "@/components/Shell";
import { Badge, Button, Card, Empty, ErrorBox, JobNotice, Loading, PageHeader, Stat, labelTone } from "@/components/ui";
import { api } from "@/lib/api";
import { compact, date, groupLabel, shortDate, SOURCE_LABEL, titleCase, vsUsual } from "@/lib/format";
import { useRunJob } from "@/lib/hooks";
import type { Group, Overview, PostRow } from "@/lib/types";

const AXIS = { fontSize: 11, fill: "var(--ink-3)" };
const TOOLTIP = { contentStyle: { background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 12, fontSize: 12, boxShadow: "var(--shadow-card)" } };

export default function AnalyticsPage() {
  const overview = useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/api/analytics/overview") });
  const run = useRunJob();
  const o = overview.data;

  return (
    <>
      <PageHeader
        title={navLabel("/analytics/")}
        subtitle="How your published posts did. “Worked” means about 30% better than your usual post on that platform, “flopped” means about 30% worse."
        action={
          <>
            {run.isPending && <span role="status" className="text-sm text-ink-2">Fetching your posts and their numbers…</span>}
            <Button busy={run.isPending} onClick={() => run.mutate("metrics")}>Fetch my posts</Button>
          </>
        }
      />
      <ErrorBox error={overview.error || run.error} />
      <JobNotice job={run.variables} run={run.data} />
      {!o ? (overview.isLoading ? <Loading /> : null) : o.totals.published === 0 ? (
        <Empty title="No published posts yet">
          Press “Fetch my posts” to bring in what you already posted on YouTube, Instagram and your LinkedIn page.
          This needs each account connected in Settings. You can also publish a post draft and paste its link.
          The numbers then appear here and teach the assistant what works.
          <div className="mt-3"><Link className="text-accent underline" href="/settings/">Connect accounts in Settings</Link>
            <span className="mx-2 text-ink-3">·</span>
            <Link className="text-accent underline" href="/actions/">Open posts to publish</Link></div>
        </Empty>
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Stat label="Published" value={o.totals.published} />
            <Stat label="Views" value={compact(o.totals.views)} />
            <Stat label="Engagement" value={compact(o.totals.engagement)} hint="Likes, comments, shares and saves" />
            <Stat label="Worked" value={o.outcomes.worked ?? 0} />
            <Stat label="Flopped" value={o.outcomes.flop ?? 0} />
          </div>
          <Card title="Weekly views">
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={o.weekly} margin={{ left: 0, right: 8, top: 8 }}>
                  <CartesianGrid stroke="var(--line)" vertical={false} />
                  <XAxis dataKey="week" tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => shortDate(String(v))} minTickGap={16} />
                  <YAxis tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => compact(Number(v))} width={44} />
                  <Tooltip {...TOOLTIP} formatter={(v) => [compact(Number(v)), "Views"]} labelFormatter={(v) => `Week of ${shortDate(String(v))}`} />
                  <Line type="monotone" dataKey="views" stroke="var(--accent)" strokeWidth={2.5} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </Card>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <GroupChart title="By platform" rows={o.by_platform} />
            <GroupChart title="By post type" rows={o.by_format} label={groupLabel} />
            <GroupChart title="By idea source" rows={o.by_source} label={(k) => SOURCE_LABEL[k] ?? k} />
          </div>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <PostTable title="Best posts" rows={o.top_posts} />
            <PostTable title="Weakest posts" rows={o.bottom_posts} />
          </div>
          <CsvImport />
        </div>
      )}
    </>
  );
}

function GroupChart({ title, rows, label = titleCase }: { title: string; rows: Group[]; label?: (k: string) => string }) {
  const data = rows.map((r) => ({ ...r, name: label(r.key) }));
  return (
    <Card title={title}>
      {!rows.length ? <p className="text-sm text-ink-3">No data.</p> : (
        <>
          <div className="h-40">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data} margin={{ left: 0, right: 0, top: 4 }}>
                <XAxis dataKey="name" tick={AXIS} tickLine={false} axisLine={false} />
                <YAxis hide />
                <Tooltip {...TOOLTIP} formatter={(v) => [compact(Number(v)), "Views"]} cursor={{ fill: "var(--panel-2)" }} />
                <Bar dataKey="views" fill="var(--accent)" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <table className="mt-2 w-full text-xs">
            <thead className="text-ink-3"><tr><th className="text-left font-medium">Group</th><th className="text-right font-medium">Posts</th><th className="text-right font-medium">vs your usual post</th></tr></thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.key}><td className="py-0.5 pr-2">{r.name}</td><td className="text-right tabular-nums">{r.posts}</td>
                  <td className="text-right tabular-nums">{r.avg_ratio === null ? "–" : `${r.avg_ratio.toFixed(1)}×`}</td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Card>
  );
}

function PostTable({ title, rows }: { title: string; rows: PostRow[] }) {
  return (
    <Card title={title}>
      {!rows.length ? <p className="text-sm text-ink-3">Shows once you have 3 or more posts on one platform that are at least 48 hours old.</p> : (
        <ul className="divide-y divide-line">
          {rows.map((r) => (
            <li key={r.action_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
              <Link href={`/actions/?id=${r.action_id}`} className="min-w-0 basis-full truncate hover:text-accent sm:basis-0 sm:flex-1">{r.title}</Link>
              <span className="text-xs text-ink-3">{titleCase(r.platform)} · {date(r.published_at)}</span>
              <span className="ml-auto text-right tabular-nums sm:ml-0">{compact(r.views)} views</span>
              {r.label && <Badge tone={labelTone(r.label)}>{vsUsual(r.ratio)}</Badge>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function CsvImport() {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<{ imported: number; unmatched: string[] } | null>(null);

  async function upload() {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      setResult(await api("/api/metrics/import", { method: "POST", form }));
      qc.invalidateQueries();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Import numbers from CSV">
      <p className="text-sm text-ink-3">
        Download your post statistics from LinkedIn or Instagram as a CSV file and upload it here. The file needs a column
        called <code>url</code> with each post&apos;s link. Columns for views, likes, comments, shares, saves and clicks are read when present.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <input aria-label="CSV file" type="file" accept=".csv,text/csv" onChange={(e) => { setResult(null); setFile(e.target.files?.[0] ?? null); }} className="min-w-0 max-w-full text-sm" />
        <Button variant="primary" busy={busy} disabled={!file} onClick={upload}>Upload</Button>
      </div>
      <div className="mt-3"><ErrorBox error={error} /></div>
      {result && (
        <p role="status" className="mt-2 text-sm">
          Imported numbers for {result.imported} {result.imported === 1 ? "post" : "posts"}.
          {result.unmatched.length > 0 && ` ${result.unmatched.length} ${result.unmatched.length === 1 ? "link did" : "links did"} not match any post you marked as published.`}
        </p>
      )}
    </Card>
  );
}
