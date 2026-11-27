"use client";

import Link from "next/link";
import { useState, type ButtonHTMLAttributes, type ReactNode } from "react";

import { friendlyError } from "@/lib/api";
import { jobResult } from "@/lib/jobs";
import type { JobRun } from "@/lib/types";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

export function Card({ title, action, children, className }: {
  title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section className={cx("min-w-0 rounded-xl border border-line bg-panel", className)}>
      {(title || action) && (
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold">{title}</h2>
          {action}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

type Variant = "primary" | "secondary" | "ghost" | "danger";

export function Button({ variant = "secondary", busy, className, children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  const styles: Record<Variant, string> = {
    primary: "bg-accent text-accent-ink hover:opacity-90",
    secondary: "border border-line bg-panel hover:bg-panel-2",
    ghost: "hover:bg-panel-2",
    danger: "border border-line bg-panel text-bad hover:bg-bad-soft",
  };
  return (
    <button
      {...rest}
      disabled={rest.disabled || busy}
      aria-busy={busy || undefined}
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-lg px-3 py-1.5 text-sm font-medium transition",
        "disabled:cursor-not-allowed disabled:opacity-50",
        styles[variant], className,
      )}
    >
      {busy && <Spinner />}
      {children}
    </button>
  );
}

export function Spinner() {
  return <span aria-hidden className="inline-block size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" />;
}

type Tone = "neutral" | "good" | "bad" | "warn" | "accent";

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  const styles: Record<Tone, string> = {
    neutral: "bg-panel-2 text-ink-2",
    good: "bg-good-soft text-good",
    bad: "bg-bad-soft text-bad",
    warn: "bg-warn-soft text-warn",
    accent: "bg-accent-soft text-accent",
  };
  return <span className={cx("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium", styles[tone])}>{children}</span>;
}

export function labelTone(label: string | null | undefined): Tone {
  return label === "worked" ? "good" : label === "flop" ? "bad" : "neutral";
}

/** "worked" / "flop" / "average" in the owner's words. */
export function outcomeLabel(label: string | null | undefined): string {
  return label === "worked" ? "Worked" : label === "flop" ? "Flopped" : label === "average" ? "Average" : "";
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="min-w-0 rounded-xl border border-line bg-panel p-4">
      <div className="text-xs font-medium text-ink-3">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="mt-1 text-xs text-ink-3">{hint}</div>}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-line px-6 py-10 text-center">
      <p className="font-medium">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-md text-sm text-ink-3">{children}</div>}
    </div>
  );
}

/** Shows any error as one plain sentence (never raw JSON or "Failed to fetch"). */
export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  return <div role="alert" className="rounded-lg bg-bad-soft px-3 py-2 text-sm text-bad">{friendlyError(error)}</div>;
}

const NOTICE_TONE = {
  good: "bg-good-soft text-good",
  neutral: "border border-line bg-panel-2 text-ink-2",
  warn: "bg-warn-soft text-warn",
  bad: "bg-bad-soft text-bad",
} as const;

/** A calm inline message, announced to screen readers. */
export function Notice({ tone = "neutral", children, onDismiss, className }: {
  tone?: keyof typeof NOTICE_TONE; children: ReactNode; onDismiss?: () => void; className?: string;
}) {
  return (
    <div role="status" className={cx("mb-4 flex items-start justify-between gap-3 rounded-lg px-3 py-2 text-sm", NOTICE_TONE[tone], className)}>
      <div className="min-w-0">{children}</div>
      {onDismiss && (
        <button type="button" onClick={onDismiss} className="shrink-0 text-xs underline-offset-2 hover:underline" aria-label="Dismiss message">
          Close
        </button>
      )}
    </div>
  );
}

/** The result of a run button: the server's summary, or counts, in plain words. */
export function JobNotice({ job, run, link }: {
  job: string | undefined; run: JobRun | undefined | null; link?: { href: string; label: string };
}) {
  if (!job || !run) return null;
  const r = jobResult(job, run);
  if (!r.text || r.tone === "bad") return null; // failures are shown by ErrorBox
  return (
    <Notice tone={r.tone}>
      {r.text}
      {link && <> <Link href={link.href} className="font-medium underline">{link.label}</Link></>}
    </Notice>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <div role="status" className="flex items-center gap-2 py-8 text-sm text-ink-3"><Spinner /> {label}</div>;
}

export function ScoreBar({ value, max = 100 }: { value: number; max?: number }) {
  const w = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-panel-2" aria-hidden>
      <div className="h-full rounded-full bg-accent" style={{ width: `${w}%` }} />
    </div>
  );
}

/** Copy text with the clipboard API, falling back to a hidden text box for older or locked-down browsers. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand?.("copy") ?? false;
      document.body.removeChild(ta);
      return ok;
    } catch {
      return false;
    }
  }
}

export function CopyButton({ text, label = "Copy", variant = "ghost", className }: {
  text: string; label?: string; variant?: Variant; className?: string;
}) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  return (
    <>
      <Button
        type="button"
        variant={variant}
        className={className ?? "px-2 py-1 text-xs"}
        onClick={async () => {
          const ok = await copyText(text);
          setState(ok ? "done" : "failed");
          setTimeout(() => setState("idle"), ok ? 1500 : 4000);
        }}
      >
        {state === "done" ? "Copied" : label}
      </Button>
      {state === "failed" && (
        <span role="status" className="text-xs text-bad">Couldn&apos;t copy. Select the text and press Ctrl+C.</span>
      )}
    </>
  );
}

export function PageHeader({ title, subtitle, action }: { title: string; subtitle?: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-ink-3">{subtitle}</p>}
      </div>
      {action && <div className="flex min-w-0 flex-wrap items-center gap-2">{action}</div>}
    </div>
  );
}

export function Tabs<T extends string>({ value, options, onChange }: {
  value: T; options: { value: T; label: string; count?: number }[]; onChange: (v: T) => void;
}) {
  return (
    <div role="tablist" className="inline-flex flex-wrap gap-1 rounded-lg bg-panel-2 p-1">
      {options.map((o) => (
        <button
          key={o.value}
          role="tab"
          aria-selected={value === o.value}
          onClick={() => onChange(o.value)}
          className={cx("rounded-md px-3 py-1 text-sm", value === o.value ? "bg-panel font-medium shadow-sm" : "text-ink-2")}
        >
          {o.label}{o.count !== undefined && <span className="ml-1 text-ink-3">{o.count}</span>}
        </button>
      ))}
    </div>
  );
}
