"use client";

import { useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";

import { api, friendlyError } from "./api";
import { ideasCreated, jobResult, jobStep } from "./jobs";
import type { JobRun } from "./types";

/** POST/PATCH/DELETE helper that refreshes the given queries on success. */
export function useApiMutation<TBody = unknown, TOut = unknown>(
  method: "POST" | "PATCH" | "PUT" | "DELETE",
  path: string | ((body: TBody) => string),
  invalidate: QueryKey[] = [],
) {
  const qc = useQueryClient();
  return useMutation<TOut, Error, TBody>({
    mutationFn: (body: TBody) =>
      api<TOut>(typeof path === "function" ? path(body) : path, {
        method,
        body: method === "DELETE" ? undefined : body,
      }),
    onSuccess: () => {
      for (const key of invalidate) qc.invalidateQueries({ queryKey: key });
    },
  });
}

/** Run one job now and wait for it. */
export function runJobRequest(job: string): Promise<JobRun> {
  return api<JobRun>(`/api/jobs/${job}/run?wait=true`, { method: "POST" });
}

/**
 * Run a job from a button. A run the server reports as "failed" becomes an error with a plain
 * reason (so ErrorBox shows it); "skipped" and "success" come back as data for <JobNotice>.
 */
export function useRunJob() {
  const qc = useQueryClient();
  return useMutation<JobRun, Error, string>({
    mutationFn: async (job: string) => {
      const run = await runJobRequest(job);
      if (run?.status === "failed") throw new Error(jobResult(job, run).text);
      return run;
    },
    onSettled: () => qc.invalidateQueries(),
  });
}

export const UNSAVED_PROMPT = "You have changes that are not saved yet. Leave this page and lose them?";

/**
 * While `dirty` is true, warn before the page is closed or reloaded, and before an in-app link
 * takes the owner away (links are intercepted before Next.js handles them).
 */
export function useUnsavedWarning(dirty: boolean, message = UNSAVED_PROMPT) {
  useEffect(() => {
    if (!dirty) return;
    const onUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = message;
      return message;
    };
    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = (e.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!a || a.target === "_blank" || a.hasAttribute("download")) return;
      const href = a.getAttribute("href") ?? "";
      if (href.startsWith("#")) return;
      if (!window.confirm(message)) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", onUnload);
    document.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("beforeunload", onUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [dirty, message]);
}

export type DiscoverOutcome = { tone: "good" | "neutral" | "bad"; text: string; ideas: number; failed: string[] };

/** The jobs behind "Find new ideas now", in order. Ranking always runs last. */
export function discoverJobs(findCompetitors: boolean): string[] {
  return [...(findCompetitors ? ["competitor_discovery"] : []), "trends", "news", "competitor_monitor", "score"];
}

/**
 * "Find new ideas now": runs each step in turn, keeps going when one step fails,
 * shows "Checking world trends… 2/5" while it works and a plain summary at the end.
 */
export function useDiscover() {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState("");
  const [outcome, setOutcome] = useState<DiscoverOutcome | null>(null);

  const start = useCallback(async (opts: { findCompetitors: boolean }) => {
    const jobs = discoverJobs(opts.findCompetitors);
    setBusy(true);
    setOutcome(null);
    let ideas = 0;
    const failed: string[] = [];
    let lastError = "";
    for (const [n, job] of jobs.entries()) {
      setStep(`${jobStep(job)}… ${n + 1}/${jobs.length}`);
      try {
        const run = await runJobRequest(job);
        if (run?.status === "failed") failed.push(job);
        else ideas += ideasCreated(job, run?.stats);
      } catch (e) {
        failed.push(job);
        lastError = friendlyError(e);
      }
    }
    await qc.invalidateQueries();
    setStep("");
    setBusy(false);
    const result = summarise(jobs, ideas, failed, lastError);
    setOutcome(result);
    return result;
  }, [qc]);

  return { start, busy, step, outcome, dismiss: () => setOutcome(null) };
}

export function summarise(jobs: string[], ideas: number, failed: string[], lastError = ""): DiscoverOutcome {
  if (failed.length === jobs.length) {
    return { tone: "bad", ideas, failed, text: lastError || "Finding ideas didn't work this time. Please try again in a minute." };
  }
  const found = ideas
    ? `Done. ${ideas} new idea${ideas === 1 ? "" : "s"} found.`
    : "Done. No new ideas this time. Try again later, or add more keywords in Settings.";
  const missed = failed.length ? ` Some steps didn't finish: ${failed.map(jobStep).join(", ")}.` : "";
  return { tone: failed.length ? "neutral" : ideas ? "good" : "neutral", ideas, failed, text: found + missed };
}
