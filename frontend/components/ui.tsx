"use client";

import { Inbox, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useState, type ButtonHTMLAttributes, type ReactNode } from "react";

import { friendlyError } from "@/lib/api";
import { jobResult } from "@/lib/jobs";
import type { JobRun } from "@/lib/types";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

export function Card({ title, action, children, className, icon: Icon, bodyClassName }: {
  title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; icon?: LucideIcon;
  bodyClassName?: string;
}) {
  return (
    <section className={cx("min-w-0 rounded-2xl border border-line bg-panel shadow-card", className)}>
      {(title || action) && (
        <header className="flex flex-wrap items-center justify-between gap-3 px-5 pt-4 pb-3">
          <h2 className="flex min-w-0 items-center gap-2 text-[15px] font-semibold tracking-tight">
            {Icon && <Icon aria-hidden className="size-4 shrink-0 text-accent" strokeWidth={2.2} />}
            {title}
          </h2>
          {action}
        </header>
      )}
      <div className={cx(title || action ? "px-5 pb-5" : "p-5", bodyClassName)}>{children}</div>
    </section>
  );
}

/** A small "See all" style link for card headers. */
export function CardLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="rounded-lg px-2 py-1 text-xs font-medium text-accent transition hover:bg-accent-soft">
      {children} <span aria-hidden>→</span>
    </Link>
  );
}

type Variant = "primary" | "secondary" | "ghost" | "danger";

export function Button({ variant = "secondary", busy, className, children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  const styles: Record<Variant, string> = {
    primary: "bg-brand text-accent-ink shadow-pop hover:brightness-110 active:brightness-95",
    secondary: "border border-line bg-panel text-ink shadow-card hover:border-line-strong hover:bg-panel-2",
    ghost: "text-ink-2 hover:bg-panel-2 hover:text-ink",
    danger: "border border-line bg-panel text-bad hover:border-bad/40 hover:bg-bad-soft",
  };
  return (
    <button
      {...rest}
      disabled={rest.disabled || busy}
      aria-busy={busy || undefined}
      className={cx(
        "inline-flex min-h-9 items-center justify-center gap-2 rounded-xl px-3.5 py-1.5 text-sm font-medium",
        "transition duration-150 disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none",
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
    neutral: "bg-panel-2 text-ink-2 ring-line",
    good: "bg-good-soft text-good ring-good/20",
    bad: "bg-bad-soft text-bad ring-bad/20",
    warn: "bg-warn-soft text-warn ring-warn/20",
    accent: "bg-accent-soft text-accent ring-accent-line",
  };
  return (
    <span className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-md px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset", styles[tone])}>
      {children}
    </span>
  );
}

/** Brand colour for each platform, shown as a small dot. */
const PLATFORM_DOT: Record<string, string> = {
  youtube: "#ff3b30",
  instagram: "#e1306c",
  linkedin: "#0a8bd6",
  facebook: "#1877f2",
  tiktok: "#25f4ee",
  x: "#8f98ac",
  twitter: "#1d9bf0",
  blog: "#22a06b",
  news: "#f59e0b",
  email: "#8b80ff",
};

export function PlatformBadge({ platform, children }: { platform: string; children: ReactNode }) {
  const color = PLATFORM_DOT[platform.toLowerCase()] ?? "var(--ink-3)";
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md bg-panel-2 px-1.5 py-0.5 text-[11px] font-medium text-ink-2 ring-1 ring-inset ring-line">
      <span aria-hidden className="size-1.5 rounded-full" style={{ background: color }} />
      {children}
    </span>
  );
}

/** Score out of 100 as a ring: green when strong, brand colour when good, grey otherwise. */
export function ScoreRing({ value, size = 44, label = "score /100" }: { value: number; size?: number; label?: string }) {
  const v = Math.max(0, Math.min(100, Math.round(value)));
  const r = 16;
  const c = 2 * Math.PI * r;
  const color = v >= 70 ? "var(--good)" : v >= 40 ? "var(--accent)" : "var(--ink-3)";
  return (
    <div className="flex shrink-0 flex-col items-center">
      <div className="relative" style={{ width: size, height: size }}>
        <svg viewBox="0 0 40 40" width={size} height={size} aria-hidden className="-rotate-90">
          <circle cx="20" cy="20" r={r} fill="none" stroke="var(--panel-3)" strokeWidth="3.5" />
          <circle cx="20" cy="20" r={r} fill="none" stroke={color} strokeWidth="3.5" strokeLinecap="round"
            strokeDasharray={`${(v / 100) * c} ${c}`} />
        </svg>
        <span className="absolute inset-0 grid place-items-center text-[13px] font-semibold tabular-nums">{v}</span>
      </div>
      <span className="mt-0.5 text-[10px] text-ink-3">{label}</span>
    </div>
  );
}

export function labelTone(label: string | null | undefined): Tone {
  return label === "worked" ? "good" : label === "flop" ? "bad" : "neutral";
}

/** "worked" / "flop" / "average" in the owner's words. */
export function outcomeLabel(label: string | null | undefined): string {
  return label === "worked" ? "Worked" : label === "flop" ? "Flopped" : label === "average" ? "Average" : "";
}

const STAT_TONE = {
  accent: "bg-accent-soft text-accent",
  good: "bg-good-soft text-good",
  warn: "bg-warn-soft text-warn",
  neutral: "bg-panel-2 text-ink-2",
} as const;

export function Stat({ label, value, hint, icon: Icon, tone = "accent" }: {
  label: string; value: ReactNode; hint?: ReactNode; icon?: LucideIcon; tone?: keyof typeof STAT_TONE;
}) {
  return (
    <div className="min-w-0 rounded-2xl border border-line bg-panel p-5 shadow-card">
      <div className="flex items-start justify-between gap-3">
        <div className="text-[13px] font-medium text-ink-3">{label}</div>
        {Icon && (
          <span className={cx("grid size-8 shrink-0 place-items-center rounded-lg", STAT_TONE[tone])}>
            <Icon aria-hidden className="size-4" strokeWidth={2.2} />
          </span>
        )}
      </div>
      <div className="mt-2 text-[28px] font-semibold leading-none tracking-tight tabular-nums">{value}</div>
      {hint && <div className="mt-2 text-xs text-ink-3">{hint}</div>}
    </div>
  );
}

export function Empty({ title, children, icon: Icon = Inbox }: { title: string; children?: ReactNode; icon?: LucideIcon }) {
  return (
    <div className="rounded-2xl border border-dashed border-line-strong/70 bg-panel-2/40 px-6 py-10 text-center">
      <span className="mx-auto mb-3 grid size-11 place-items-center rounded-xl bg-accent-soft text-accent">
        <Icon aria-hidden className="size-5" />
      </span>
      <p className="font-semibold">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-md text-sm text-ink-3">{children}</div>}
    </div>
  );
}

/** Shows any error as one plain sentence (never raw JSON or "Failed to fetch"). */
export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  return <div role="alert" className="rounded-xl border border-bad/25 bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{friendlyError(error)}</div>;
}

const NOTICE_TONE = {
  good: "border border-good/25 bg-good-soft text-good",
  neutral: "border border-line bg-panel-2 text-ink-2",
  warn: "border border-warn/25 bg-warn-soft text-warn",
  bad: "border border-bad/25 bg-bad-soft text-bad",
} as const;

/** A calm inline message, announced to screen readers. */
export function Notice({ tone = "neutral", children, onDismiss, className }: {
  tone?: keyof typeof NOTICE_TONE; children: ReactNode; onDismiss?: () => void; className?: string;
}) {
  return (
    <div role="status" className={cx("animate-rise mb-4 flex items-start justify-between gap-3 rounded-xl px-3.5 py-2.5 text-sm", NOTICE_TONE[tone], className)}>
      <div className="min-w-0">{children}</div>
      {onDismiss && (
        <button type="button" onClick={onDismiss} className="shrink-0 rounded-md px-1.5 text-xs font-medium opacity-80 hover:opacity-100 hover:underline" aria-label="Dismiss message">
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
  return <div role="status" className="flex items-center justify-center gap-2 py-10 text-sm text-ink-3"><Spinner /> {label}</div>;
}

export function ScoreBar({ value, max = 100 }: { value: number; max?: number }) {
  const w = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-panel-3" aria-hidden>
      <div className="bg-brand h-full rounded-full" style={{ width: `${w}%` }} />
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

export function PageHeader({ title, subtitle, action, eyebrow }: {
  title: string; subtitle?: ReactNode; action?: ReactNode; eyebrow?: ReactNode;
}) {
  return (
    <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0 max-w-3xl">
        {eyebrow && <div className="mb-1.5 text-xs font-semibold uppercase tracking-[0.14em] text-accent">{eyebrow}</div>}
        <h1 className="text-[26px] font-semibold leading-tight tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1.5 text-sm leading-relaxed text-ink-3">{subtitle}</p>}
      </div>
      {action && <div className="flex min-w-0 flex-wrap items-center gap-2">{action}</div>}
    </div>
  );
}

export function Tabs<T extends string>({ value, options, onChange }: {
  value: T; options: { value: T; label: string; count?: number }[]; onChange: (v: T) => void;
}) {
  return (
    <div role="tablist" className="inline-flex flex-wrap gap-1 rounded-xl border border-line bg-panel-2 p-1">
      {options.map((o) => (
        <button
          key={o.value}
          role="tab"
          aria-selected={value === o.value}
          onClick={() => onChange(o.value)}
          className={cx("rounded-lg px-3 py-1.5 text-sm transition",
            value === o.value ? "bg-panel font-medium text-ink shadow-card ring-1 ring-line" : "text-ink-3 hover:text-ink")}
        >
          {o.label}
          {o.count !== undefined && (
            <span className={cx("ml-1.5 rounded-md px-1.5 text-[11px] tabular-nums",
              value === o.value ? "bg-accent-soft text-accent" : "bg-panel-3 text-ink-3")}>{o.count}</span>
          )}
        </button>
      ))}
    </div>
  );
}
