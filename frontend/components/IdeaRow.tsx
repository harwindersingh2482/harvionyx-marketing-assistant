"use client";

import Link from "next/link";

import { expiresText, isPast, SOURCE_LABEL, titleCase } from "@/lib/format";
import type { Idea } from "@/lib/types";
import { Badge, labelTone } from "./ui";

/** "A similar post worked" / "flopped" / "did about average". */
export function similarPostText(label: string | null | undefined): string {
  if (label === "worked") return "A similar post worked";
  if (label === "flop") return "A similar post flopped";
  return "A similar post did about average";
}

export function IdeaRow({ idea, rank }: { idea: Idea; rank?: number }) {
  const past = idea.past_evidence?.[0];
  const score = Math.round(idea.priority_score);
  return (
    <li>
      <Link href={`/ideas/?id=${idea.id}`} className="flex items-start gap-3 py-3 hover:bg-panel-2/60">
        {rank !== undefined && <span className="w-5 pt-0.5 text-right text-sm font-semibold text-ink-3">{rank}</span>}
        <div className="min-w-0 flex-1">
          <div className="break-words font-medium leading-snug">{idea.title}</div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-ink-3">
            <Badge tone={idea.source === "trend_fusion" ? "accent" : "neutral"}>{SOURCE_LABEL[idea.source] ?? titleCase(idea.source)}</Badge>
            {idea.target_platforms.map((p) => <Badge key={p}>{titleCase(p)}</Badge>)}
            {past && <Badge tone={labelTone(past.label)}>{similarPostText(past.label)}</Badge>}
            {idea.expires_at && (
              <span className={isPast(idea.expires_at) ? "font-medium text-warn" : undefined}>{expiresText(idea.expires_at)}</span>
            )}
          </div>
        </div>
        <div className="shrink-0 text-right">
          <div className="text-lg font-semibold tabular-nums">{score}</div>
          <div className="text-[11px] text-ink-3">score /100</div>
        </div>
      </Link>
    </li>
  );
}
