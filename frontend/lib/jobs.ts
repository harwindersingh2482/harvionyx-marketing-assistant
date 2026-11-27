// Plain-English names and result sentences for the background jobs the owner can run by hand.

import type { JobInfo, JobRun } from "./types";

/** What the job is doing, shown while it runs ("Checking world trends…"). */
export const JOB_STEP: Record<string, string> = {
  competitor_discovery: "Finding competitors",
  trends: "Checking world trends",
  news: "Reading news",
  competitor_monitor: "Checking competitors' latest posts",
  score: "Ranking ideas",
  metrics: "Fetching your posts and their numbers",
  learning: "Updating what worked",
  learning_ideas: "Suggesting ideas from wins",
};

/** Name of the job in the Settings list of automatic updates. */
export const JOB_NAME: Record<string, string> = {
  trends: "World trends",
  news: "News in your niche",
  competitor_monitor: "Competitors' latest posts",
  competitor_discovery: "Find new competitors",
  metrics: "Your posts and their numbers",
  learning: "What worked",
  learning_ideas: "Ideas from what worked",
  score: "Rank new ideas",
};

export const jobStep = (job: string) => JOB_STEP[job] ?? "Working";

function num(v: unknown): number {
  return typeof v === "number" && Number.isFinite(v) ? v : 0;
}

function get(obj: unknown, ...path: string[]): unknown {
  let cur = obj;
  for (const k of path) {
    if (!cur || typeof cur !== "object") return undefined;
    cur = (cur as Record<string, unknown>)[k];
  }
  return cur;
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** How many new ideas a finished job added (used for the dashboard's final summary). */
export function ideasCreated(job: string, stats: Record<string, unknown> | undefined): number {
  if (!stats) return 0;
  if (job === "trends") return num(get(stats, "fusion", "ideas"));
  if (job === "news") return num(get(stats, "collect", "created"));
  if (job === "competitor_monitor") return num(get(stats, "monitor", "ideas"));
  if (job === "learning_ideas") return num(get(stats, "ideas", "created"));
  return 0;
}

/** Count-based sentence used when the server gives no summary of its own. */
function fallback(job: string, s: Record<string, unknown>): string {
  switch (job) {
    case "trends": {
      const t = num(get(s, "collect", "created")), i = num(get(s, "fusion", "ideas"));
      return `Found ${plural(t, "new trend")} and made ${plural(i, "new idea")}.`;
    }
    case "news":
      return `Found ${plural(num(get(s, "collect", "created")), "new news story", "new news stories")}.`;
    case "competitor_monitor": {
      const c = num(get(s, "monitor", "competitors")), b = num(get(s, "monitor", "breakouts"));
      return c ? `Checked ${plural(c, "competitor")} and spotted ${plural(b, "post")} doing unusually well.`
        : "No competitors to check yet. Use “Find competitors” first.";
    }
    case "competitor_discovery": {
      const n = num(s.new);
      if (n) return `Found ${plural(n, "new competitor")}.`;
      return num(s.candidates)
        ? "No new competitors this time. The ones found are already on your list."
        : "No competitors found. Add a free web search or YouTube key in Settings → API keys, or add competitors by hand.";
    }
    case "score":
      return num(s.scored) ? `Ranked ${plural(num(s.scored), "new idea")}.` : "All ideas are already ranked.";
    case "metrics": {
      const added = num(get(s, "own_posts", "imported")), u = num(get(s, "metrics", "updated"));
      const brought = added ? `Brought in ${plural(added, "new post")} from your accounts. ` : "";
      return u ? `${brought}Updated the numbers for ${plural(u, "post")}.`
        : `${brought}No new numbers. Connect YouTube, Instagram or LinkedIn in Settings so your posts are fetched automatically.`;
    }
    case "learning": {
      const l = num(get(s, "learnings", "learnings"));
      return l ? `Found ${plural(l, "pattern")} in your results.` : "Nothing new to learn yet. Publish a few more posts and add their numbers.";
    }
    case "learning_ideas": {
      const c = num(get(s, "ideas", "created"));
      return c ? `Added ${plural(c, "new idea")} based on what worked.`
        : "No wins yet. Publish a few posts and enter their numbers first.";
    }
    default:
      return "Done.";
  }
}

export type JobOutcome = { tone: "good" | "neutral" | "bad"; text: string };

const ERROR_PREFIX = /^stopped with an error:\s*/i;

/** Text that reads like code (JSON, HTML, a Python exception name or traceback) is never shown as-is. */
function looksTechnical(msg: string): boolean {
  const t = msg.trim();
  return /^[[{<]/.test(t) || /Traceback|\b\w+(Error|Exception)\b|errno|0x[0-9a-f]+/i.test(t);
}

/**
 * The server's own sentence for a run. The scheduler stores it in `message` (a finished run's summary,
 * or why it failed / was skipped) and repeats a success summary in `stats.summary`.
 */
function serverText(run: Partial<JobRun>): string {
  for (const v of [run.summary, run.stats?.summary, run.message]) {
    if (typeof v === "string" && v.trim()) return v.trim();
  }
  return "";
}

/** Why a run failed, in plain words. Technical details from inside the app are not passed on. */
function failureText(job: string, msg: string): string {
  const generic = `${jobStep(job)} didn't work this time. Please try again in a minute.`;
  if (!msg) return generic;
  if (ERROR_PREFIX.test(msg)) {
    const detail = msg.replace(ERROR_PREFIX, "").trim();
    return detail && detail.length <= 160 && !looksTechnical(detail) ? `${generic} Details: ${detail}` : generic;
  }
  return looksTechnical(msg) ? generic : msg;
}

/** One plain sentence about a finished run: the server's summary when it has one, else counts. */
export function jobResult(job: string, run: Partial<JobRun> | null | undefined): JobOutcome {
  if (!run) return { tone: "neutral", text: "" };
  const server = serverText(run);
  if (run.status === "failed") return { tone: "bad", text: failureText(job, server) };
  if (run.status === "skipped") {
    if (server && !looksTechnical(server)) return { tone: "neutral", text: server };
    const busy = /already running/i.test(run.message ?? "");
    return { tone: "neutral", text: busy
      ? `${jobStep(job)} is already running. Results will appear when it finishes.`
      : `${jobStep(job)} was skipped this time.` };
  }
  const stats = run.stats ?? {};
  // Without a search or YouTube key nothing can be found: say how to fix that, not just "none found".
  const noCandidates = job === "competitor_discovery" && !num(stats.new) && !num(stats.candidates);
  const text = noCandidates || !server || looksTechnical(server) ? fallback(job, stats) : server;
  return { tone: foundNothing(job, stats) ? "neutral" : "good", text };
}

/** True when a successful run produced nothing new (shown as a calm note, not a green success). */
function foundNothing(job: string, s: Record<string, unknown>): boolean {
  switch (job) {
    case "trends": return !num(get(s, "collect", "created")) && !num(get(s, "fusion", "ideas"));
    case "news": return !num(get(s, "collect", "created"));
    case "competitor_monitor": return !num(get(s, "monitor", "competitors"));
    case "competitor_discovery": return !num(s.new);
    case "metrics": return !num(get(s, "metrics", "updated")) && !num(get(s, "own_posts", "imported"));
    case "learning": return !num(get(s, "learnings", "learnings"));
    case "learning_ideas": return !num(get(s, "ideas", "created"));
    default: return false;
  }
}

/** Plain reason shown under a run that did not finish, or "" when there is nothing to explain. */
export function lastRunNote(j: Pick<JobInfo, "name" | "last_run">): string {
  const r = j.last_run;
  if (!r || (r.status !== "failed" && r.status !== "skipped")) return "";
  return jobResult(j.name, r).text;
}

/** The question asked before a saved API key is removed. */
export function removeKeyPrompt(label: string): string {
  return `Remove your ${label}? You will need to paste it again to reconnect.`;
}
