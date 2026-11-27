"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { navLabel } from "@/components/Shell";
import { Button, Card, CopyButton, ErrorBox, Loading, PageHeader, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, titleCase } from "@/lib/format";
import type { Funnel, Snippet } from "@/lib/types";

const STEPS = ["visit", "signup", "lead", "purchase"] as const;
const STEP_LABEL: Record<(typeof STEPS)[number], string> = { visit: "Visits", signup: "Sign-ups", lead: "Leads", purchase: "Purchases" };

export default function CommercePage() {
  const funnel = useQuery({ queryKey: ["funnel"], queryFn: () => api<Funnel>("/api/commerce/funnel") });
  const snippet = useQuery({ queryKey: ["snippet"], queryFn: () => api<Snippet>("/api/commerce/snippet") });
  const f = funnel.data;
  const max = f ? Math.max(1, ...STEPS.map((s) => f.totals[s])) : 1;
  const noEvents = !!f && STEPS.every((s) => !f.totals[s]);

  return (
    <>
      <PageHeader
        title={navLabel("/commerce/")}
        subtitle="Which posts bring visits, sign-ups and sales on your website, over the last 90 days. This page is optional."
      />
      <ErrorBox error={funnel.error || snippet.error} />
      {!f ? (funnel.isLoading ? <Loading /> : null) : (
        <div className="space-y-6">
          {noEvents && (
            <div className="rounded-2xl border border-line bg-panel-2 p-5 text-sm leading-relaxed text-ink-2">
              <strong>Nothing tracked yet.</strong> Numbers appear here once your website sends visits from your post links.
              See “Website tracking” at the bottom of this page. Until then, each post&apos;s tracking link still shows up in
              your website&apos;s own statistics (for example Google Analytics).
            </div>
          )}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Visits from posts" value={f.totals.visit} />
            <Stat label="Sign-ups and leads" value={f.totals.signup + f.totals.lead} hint={`${f.conversion.visit_to_signup ?? 0}% of visits`} />
            <Stat label="Purchases" value={f.totals.purchase} hint={`${f.conversion.signup_to_purchase ?? 0}% of sign-ups`} />
            <Stat label="Revenue (USD)" value={money(f.revenue)} />
          </div>
          <Card title="From visit to sale">
            <ul className="space-y-2">
              {STEPS.map((s) => (
                <li key={s} className="flex items-center gap-3 text-sm">
                  <span className="w-20 shrink-0 text-ink-2">{STEP_LABEL[s]}</span>
                  <div className="h-6 min-w-0 flex-1 overflow-hidden rounded bg-panel-2">
                    <div className="h-full rounded bg-accent" style={{ width: `${(f.totals[s] / max) * 100}%` }} />
                  </div>
                  <span className="w-12 shrink-0 text-right tabular-nums">{f.totals[s]}</span>
                </li>
              ))}
            </ul>
          </Card>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <Card title="By platform">
              {!f.by_platform.length ? <p className="text-sm text-ink-3">No visits from your posts yet.</p> : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="text-xs text-ink-3"><tr><th className="text-left font-medium">Platform</th><th className="text-right font-medium">Visits</th><th className="text-right font-medium">Sign-ups</th><th className="text-right font-medium">Revenue</th></tr></thead>
                    <tbody>{f.by_platform.map((r) => (
                      <tr key={r.platform}><td className="py-1">{titleCase(r.platform)}</td><td className="text-right tabular-nums">{r.visit}</td>
                        <td className="text-right tabular-nums">{Number(r.signup) + Number(r.lead)}</td><td className="text-right tabular-nums">{money(r.revenue)}</td></tr>
                    ))}</tbody>
                  </table>
                </div>
              )}
            </Card>
            <Card title="Ideas that sell">
              {!f.top_ideas.length ? <p className="text-sm text-ink-3">Each post&apos;s tracking link tells the app which idea a visitor came from.</p> : (
                <ul className="space-y-2 text-sm">
                  {f.top_ideas.map((r) => (
                    <li key={`${r.idea_id}-${r.platform}`} className="flex flex-wrap items-center justify-between gap-2">
                      <Link href={`/ideas/?id=${r.idea_id}`} className="min-w-0 break-words hover:text-accent">
                        {r.title || `Idea ${r.idea_id}`}{r.platform && ` · ${titleCase(String(r.platform))}`}
                      </Link>
                      <span className="shrink-0 tabular-nums text-ink-3">{r.visit} visits · {money(r.revenue)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
          <TrackingCard snippet={snippet.data} loading={snippet.isLoading} />
        </div>
      )}
    </>
  );
}

function TrackingCard({ snippet, loading }: { snippet: Snippet | undefined; loading: boolean }) {
  const [showAnyway, setShowAnyway] = useState(false);
  if (loading) return <Card title="Website tracking (optional)"><Loading /></Card>;
  if (!snippet) return null;
  const reachable = snippet.reachable !== false;
  const show = reachable || showAnyway;

  return (
    <Card title="Website tracking (optional)" action={show && <CopyButton text={snippet.snippet} label="Copy code" />}>
      {!reachable && (
        <div className="mb-3 rounded-lg bg-warn-soft p-3 text-sm text-warn" data-testid="tracking-unreachable">
          <p>
            {snippet.message ||
              "Website tracking is optional. It only works when your website can reach this app over the internet, and right now the app runs only on this PC."}
          </p>
          <p className="mt-2">
            You do not need it to use the rest of the app. The tracking link in each post still shows which posts bring
            visitors in your website&apos;s own statistics.
          </p>
          {!showAnyway && (
            <Button type="button" variant="ghost" className="mt-2 px-2 py-1 text-xs" onClick={() => setShowAnyway(true)}>
              Show the code anyway
            </Button>
          )}
        </div>
      )}
      {show && (
        <>
          <p className="mb-3 text-sm text-ink-3">
            Send this code to whoever looks after your website, or paste it into your website builder&apos;s
            “custom code” or footer box. It counts a visit when someone arrives from one of your post links.
            {" "}For sign-ups and sales, your web person can add <code>harvionyx(&quot;signup&quot;)</code> or{" "}
            <code>harvionyx(&quot;purchase&quot;, 49)</code> (the amount in US dollars) on those pages.
          </p>
          <pre className="overflow-x-auto rounded-lg bg-panel-2 p-3 font-mono text-xs">{snippet.snippet}</pre>
        </>
      )}
    </Card>
  );
}
