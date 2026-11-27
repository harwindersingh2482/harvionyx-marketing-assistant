export function compact(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  return new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(n);
}

export function pct(n: number | null | undefined, digits = 1): string {
  if (n === null || n === undefined) return "–";
  return `${n > 0 ? "+" : ""}${n.toFixed(digits)}%`;
}

/** Money in US dollars (the tracking snippet sends plain numbers, so the currency is shown as USD). */
export function money(n: number): string {
  return new Intl.NumberFormat("en", { style: "currency", currency: "USD", maximumFractionDigits: 2 }).format(n);
}

/** "3h ago", "in 2d" relative to now; under a minute is "just now". */
export function ago(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "–";
  const diff = (now.getTime() - new Date(iso).getTime()) / 1000;
  const abs = Math.abs(diff);
  if (abs < 60) return "just now";
  const unit =
    abs < 3600 ? [Math.round(abs / 60), "m"] :
    abs < 86400 ? [Math.round(abs / 3600), "h"] :
    [Math.round(abs / 86400), "d"];
  return diff >= 0 ? `${unit[0]}${unit[1]} ago` : `in ${unit[0]}${unit[1]}`;
}

export function isPast(iso: string | null | undefined, now: Date = new Date()): boolean {
  return !!iso && new Date(iso).getTime() < now.getTime();
}

/** "expires in 2d", or "expired" once the date has passed. */
export function expiresText(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "";
  return isPast(iso, now) ? "expired" : `expires ${ago(iso, now)}`;
}

/** "due in 2d", or "overdue" once the date has passed. */
export function dueText(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "no due date";
  return isPast(iso, now) ? "overdue" : `due ${ago(iso, now)}`;
}

export function date(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

/** "23 Nov" for chart axes (week starts). */
export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

const BRANDS: Record<string, string> = { linkedin: "LinkedIn", youtube: "YouTube", instagram: "Instagram", csv: "CSV", url: "URL", llm: "LLM" };

export function titleCase(s: string): string {
  return s.replace(/_/g, " ").replace(/\b\w+/g, (w) => BRANDS[w.toLowerCase()] ?? w[0].toUpperCase() + w.slice(1));
}

/** "text_post" -> "Text post" (sentence case, brand names kept). */
export function sentenceCase(s: string): string {
  const t = titleCase(s);
  return t.replace(/ (\w+)/g, (m, w: string) => (BRANDS[w.toLowerCase()] ? m : ` ${w.toLowerCase()}`));
}

/** "linkedin:text_post" -> "LinkedIn · Text post"; plain keys are title-cased. */
export function groupLabel(key: string): string {
  const [a, b] = key.split(":");
  return b ? `${titleCase(a)} · ${sentenceCase(b)}` : titleCase(a);
}

export const SOURCE_LABEL: Record<string, string> = {
  trend_fusion: "Trend idea",
  news: "News",
  competitor: "Competitor hit",
  manual: "Added by you",
  ai_learning: "From what worked",
  own_post: "Your own post",
};

/** One owner-facing name for each post status. */
export const ACTION_STATUS_LABEL: Record<string, string> = {
  to_create: "Draft",
  ready: "Ready to post",
  published: "Published",
  skipped: "Skipped",
};

export const IDEA_STATUS_LABEL: Record<string, string> = {
  new: "New",
  scored: "Ranked",
  in_progress: "Post drafts made",
  published: "Published",
  rejected: "Rejected",
  duplicate: "Duplicate",
  expired: "Expired",
};

/** Who wrote a post draft, in plain words. */
export function writtenBy(generatedBy: string | null | undefined): string {
  if (!generatedBy) return "";
  return generatedBy === "template" ? "Basic draft (no AI key): review before posting" : "Written by AI";
}

export function scoredBy(by: string | null | undefined): string {
  if (!by) return "";
  return by === "heuristic" ? "Basic ranking (no AI key)" : "Ranked by AI";
}

export function metricSource(source: string | null | undefined): string {
  return source === "manual" ? "entered by you" : source === "csv" ? "imported from a file" : "updated automatically";
}

/** 2.1 -> "2.1× your usual". */
export function vsUsual(ratio: number | null | undefined, digits = 1): string {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio)) return "–";
  return `${ratio.toFixed(digits)}× your usual`;
}

/** How often an automatic update runs. */
export function everyLabel(hours: number | null | undefined): string {
  if (!hours) return "After each scan";
  if (hours === 24) return "Daily";
  if (hours === 168) return "Weekly";
  if (hours % 24 === 0) return `Every ${hours / 24} days`;
  return hours === 1 ? "Every hour" : `Every ${hours} hours`;
}

export const JOB_STATUS_LABEL: Record<string, string> = {
  running: "Running",
  success: "Done",
  failed: "Didn't work",
  skipped: "Skipped",
};

/** Why a trend was blocked, in plain words. */
export function trendReason(reason: string | null | undefined): string {
  const r = (reason || "").trim();
  if (!r) return "unsafe topic";
  let m = r.match(/^sensitive topic \((.+)\)$/i);
  if (m) return `sensitive topic: "${m[1]}"`;
  m = r.match(/^brand avoid-list \((.+)\)$/i);
  if (m) return `on your avoid list: "${m[1]}"`;
  m = r.match(/^AI review:\s*(.*)$/i);
  if (m) return m[1] ? `AI check: ${m[1]}` : "AI check";
  return r.charAt(0).toLowerCase() + r.slice(1);
}

/** Text for one brief, ready to paste into the platform. */
export function postText(b: { hook: string; body: string; cta: string; hashtags: string[] }): string {
  const parts = [b.hook, b.body, b.cta, b.hashtags.map((h) => (h.startsWith("#") ? h : `#${h}`)).join(" ")];
  return parts.filter((p) => p && p.trim()).join("\n\n");
}
