"use client";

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
    <div className="mb-6 rounded-xl border border-accent/30 bg-accent-soft p-4 text-sm">
      <strong>Start here.</strong> Add {missing.length === 1 ? "this" : "these"} in Settings so the assistant can find ideas that fit you:
      <ul className="mt-1 list-disc pl-5">{missing.map((m) => <li key={m}>{m}</li>)}</ul>
      <Link href="/settings/" className="mt-2 inline-block font-medium text-accent underline">Open Settings</Link>
    </div>
  );
}
