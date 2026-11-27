"use client";

import Link from "next/link";

import { expiresText, isPast, SOURCE_LABEL, titleCase } from "@/lib/format";
import type { Idea } from "@/lib/types";
import { Badge, cx, labelTone, PlatformBadge, ScoreRing } from "./ui";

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
      <Link
        href={`/ideas/?id=${idea.id}`}
        className="group -mx-3 flex items-center gap-3.5 rounded-xl px-3 py-3 transition-colors hover:bg-panel-2"
      >
        {rank !== undefined && (
          <span
            className={cx(
              "grid h-7 w-7 shrink-0 place-items-center rounded-lg text-xs font-bold tabular-nums",
              rank <= 3 ? "bg-brand text-white shadow-pop" : "bg-panel-3 text-ink-2",
            )}
          >
            {rank}
          </span>
        )}
        <div className="min-w-0 flex-1">
          <div className="break-words font-medium leading-snug text-ink group-hover:text-accent">{idea.title}</div>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-ink-3">
            <Badge tone={idea.source === "trend_fusion" ? "accent" : "neutral"}>{SOURCE_LABEL[idea.source] ?? titleCase(idea.source)}</Badge>
            {idea.target_platforms.map((p) => <PlatformBadge key={p} platform={p}>{titleCase(p)}</PlatformBadge>)}
            {past && <Badge tone={labelTone(past.label)}>{similarPostText(past.label)}</Badge>}
            {idea.expires_at && (
              <span className={isPast(idea.expires_at) ? "font-medium text-warn" : undefined}>{expiresText(idea.expires_at)}</span>
            )}
          </div>
        </div>
        <ScoreRing value={score} />
      </Link>
    </li>
  );
}
