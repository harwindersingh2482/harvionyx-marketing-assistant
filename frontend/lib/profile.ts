import type { Platform, Profile } from "./types";

export const splitList = (s: string) => s.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);

export type FormState = {
  brand_name: string; niche: string; offerings: string; audience: string; tone: string;
  keywords: string; avoid_topics: string; target_countries: string; rss_feeds: string;
  website_url: string; own_youtube_channel: string; own_instagram_username: string;
  platforms: Platform[]; weights: Record<string, string>;
};

export function toForm(p: Profile): FormState {
  const weights = { ...p.default_weights, ...p.scoring_weights };
  return {
    brand_name: p.brand_name, niche: p.niche, offerings: p.offerings, audience: p.audience, tone: p.tone,
    keywords: p.keywords.join(", "), avoid_topics: p.avoid_topics.join(", "),
    target_countries: p.target_countries.join(", "), rss_feeds: p.rss_feeds.join("\n"),
    website_url: p.website_url, own_youtube_channel: p.own_youtube_channel, own_instagram_username: p.own_instagram_username,
    platforms: p.platforms,
    weights: Object.fromEntries(Object.entries(weights).map(([k, v]) => [k, String(v)])),
  };
}

export function toPayload(f: FormState) {
  const countries = splitList(f.target_countries).map((c) => c.toUpperCase());
  return {
    brand_name: f.brand_name, niche: f.niche, offerings: f.offerings, audience: f.audience, tone: f.tone,
    keywords: splitList(f.keywords), avoid_topics: splitList(f.avoid_topics),
    target_countries: countries.length ? countries : ["GLOBAL"],
    rss_feeds: splitList(f.rss_feeds),
    website_url: f.website_url, own_youtube_channel: f.own_youtube_channel, own_instagram_username: f.own_instagram_username,
    platforms: f.platforms,
    scoring_weights: weightsPayload(f.weights),
  };
}

/**
 * Blank or invalid weights are left out, so the app uses its default for that factor
 * (a blank box must never silently switch a factor off). A typed 0 still means "ignore".
 */
export function weightsPayload(weights: Record<string, string>): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(weights)) {
    const s = String(v ?? "").trim();
    const n = Number(s);
    if (s !== "" && Number.isFinite(n) && n >= 0) out[k] = n;
  }
  return out;
}

/** True when the form differs from what is saved. */
export function isDirty(form: FormState | null, saved: Profile | undefined): boolean {
  if (!form || !saved) return false;
  return JSON.stringify(toPayload(form)) !== JSON.stringify(toPayload(toForm(saved)));
}
