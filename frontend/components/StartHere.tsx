"use client";

import { ArrowRight, Circle, Rocket } from "lucide-react";
import Link from "next/link";

import type { Profile } from "@/lib/types";

/** What is still missing before the assistant can do a good job. */
export function missingSetup(p: Profile | undefined): string[] {
  if (!p) return [];
  const out: string[] = [];
  if (!p.niche?.trim()) out.push("Your niche (what your business is about)");
  if (!p.website_url?.trim()) out.push("Your website (so each post gets a link that counts visitors)");
  return out;
}

/** Dashboard checklist shown until the niche and website are filled in. */
export function StartHere({ profile }: { profile: Profile | undefined }) {
  const missing = missingSetup(profile);
  if (!missing.length) return null;
  return (
    <div className="relative mb-6 overflow-hidden rounded-2xl border border-accent-line bg-accent-soft p-5 text-sm shadow-card">
      <div aria-hidden className="bg-brand pointer-events-none absolute -right-16 -top-20 size-56 rounded-full opacity-15 blur-3xl" />
      <div className="relative flex flex-col gap-4 sm:flex-row sm:items-center">
        <span className="bg-brand grid size-11 shrink-0 place-items-center rounded-xl text-white shadow-pop">
          <Rocket aria-hidden className="size-5" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-ink">
            <strong className="font-semibold">Start here.</strong> Add {missing.length === 1 ? "this" : "these"} in Settings so the assistant can find ideas that fit you:
          </p>
          <ul className="mt-2 space-y-1">
            {missing.map((m) => (
              <li key={m} className="flex items-start gap-2 text-ink-2">
                <Circle aria-hidden className="mt-0.5 size-3.5 shrink-0 text-accent" strokeWidth={2.5} />
                <span>{m}</span>
              </li>
            ))}
          </ul>
        </div>
        <Link
          href="/settings/"
          className="bg-brand inline-flex shrink-0 items-center gap-1.5 self-start rounded-xl px-4 py-2 font-medium text-white shadow-pop transition hover:brightness-110 sm:self-center"
        >
          Open Settings <ArrowRight aria-hidden className="size-4" />
        </Link>
      </div>
    </div>
  );
}
