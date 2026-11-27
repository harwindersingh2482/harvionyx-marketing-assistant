// Shapes returned by the FastAPI backend (see backend/app/models.py and app/api/*).

export type Platform = "linkedin" | "instagram" | "youtube";

export const PLATFORMS: Platform[] = ["linkedin", "instagram", "youtube"];

export const FORMATS: Record<Platform, string[]> = {
  linkedin: ["text_post", "carousel"],
  instagram: ["carousel", "reel"],
  youtube: ["short", "long_video"],
};

export interface Me {
  user: { id: number; email: string; name: string };
  workspace: { id: number; name: string; plan: string; plan_name: string; features: string[]; limits: Record<string, number> };
}

export interface Profile {
  brand_name: string;
  niche: string;
  offerings: string;
  audience: string;
  keywords: string[];
  target_countries: string[];
  tone: string;
  avoid_topics: string[];
  platforms: Platform[];
  rss_feeds: string[];
  website_url: string;
  own_youtube_channel: string;
  own_instagram_username: string;
  scoring_weights: Record<string, number>;
  default_weights: Record<string, number>;
}

export interface Trend {
  id: number;
  title: string;
  description: string;
  url: string;
  sources: string[];
  countries: string[];
  strength: number;
  is_safe: boolean;
  safety_reason: string;
  fused: boolean;
  first_seen: string;
  last_seen: string;
}

export interface Growth {
  followers: number;
  posts: number;
  weekly_growth_pct: number | null;
  captured_at: string;
}

export interface Competitor {
  id: number;
  name: string;
  website: string;
  tier: string;
  source: string;
  status: string;
  reason: string;
  youtube_channel_id: string;
  youtube_handle: string;
  instagram_username: string;
  linkedin_url: string;
  last_checked_at: string | null;
  growth: Record<string, Growth>;
  posts: number;
  breakouts: number;
}

export interface CompetitorPost {
  id: number;
  competitor_id: number;
  platform: string;
  title: string;
  url: string;
  media_type: string;
  published_at: string | null;
  views: number;
  likes: number;
  comments: number;
  is_breakout: boolean;
  breakout_ratio: number;
  analysis: string;
}

export interface Evidence {
  action_id: number;
  title: string;
  platform: string;
  format: string;
  label: "worked" | "average" | "flop";
  ratio: number;
  similarity: number;
  published_url: string;
  published_at: string | null;
  repeat: boolean;
}

export interface Idea {
  id: number;
  title: string;
  description: string;
  source: string;
  source_url: string;
  author: string;
  views: number;
  ai_summary: string;
  angles: string[];
  target_platforms: Platform[];
  scores: Record<string, number>;
  priority_score: number;
  past_evidence: Evidence[];
  scored_by: string;
  status: string;
  expires_at: string | null;
  created_at: string;
  trend?: Trend | null;
  actions?: Action[];
}

export interface Slide {
  headline: string;
  body: string;
  image_prompt: string;
}

export interface Scene {
  time: string;
  visual: string;
  voiceover: string;
  on_screen_text: string;
}

export interface VideoBrief {
  concept: string;
  duration: string;
  hook: string;
  scenes: Scene[];
  b_roll: string[];
  thumbnail_prompt: string;
}

export interface Brief {
  id: number;
  platform: Platform;
  format: string;
  title: string;
  hook: string;
  body: string;
  hashtags: string[];
  cta: string;
  image_prompts: string[];
  carousel_slides: Slide[];
  video_brief: VideoBrief | Record<string, never>;
  tracking_url: string;
  warnings: string[];
  generated_by: string;
}

export interface Metric {
  id: number;
  captured_at: string;
  views: number;
  likes: number;
  comments: number;
  shares: number;
  saves: number;
  clicks: number;
  source: string;
}

export interface Outcome {
  label: "worked" | "average" | "flop";
  ratio: number;
  baseline_size: number;
}

export interface Action {
  id: number;
  idea_id: number;
  brief_id: number;
  platform: Platform;
  format: string;
  status: "to_create" | "ready" | "published" | "skipped";
  priority: number;
  due_at: string | null;
  published_url: string;
  published_at: string | null;
  notes: string;
  created_at: string;
  brief?: Brief | null;
  idea?: { id: number; title: string; source: string; priority_score: number; past_evidence: Evidence[] } | null;
  latest_metric?: Metric | null;
  outcome?: Outcome | null;
  metrics?: Metric[];
}

export interface Group {
  key: string;
  posts: number;
  views: number;
  engagement: number;
  worked: number;
  flop: number;
  avg_ratio: number | null;
}

export interface PostRow {
  action_id: number;
  title: string;
  platform: string;
  format: string;
  url: string;
  published_at: string | null;
  views: number;
  engagement: number;
  label: string | null;
  ratio: number | null;
}

export interface Overview {
  totals: Record<string, number>;
  actions: Record<string, number>;
  ideas: Record<string, number>;
  outcomes: Record<string, number>;
  by_platform: Group[];
  by_format: Group[];
  by_source: Group[];
  weekly: { week: string; posts: number; views: number; engagement: number }[];
  top_posts: PostRow[];
  bottom_posts: PostRow[];
  posts: PostRow[];
  competitors: { id: number; name: string; tier: string; growth: Record<string, Growth> }[];
}

export interface Learning {
  id: number;
  key: string;
  dimension: string;
  statement: string;
  explanation: string;
  polarity: number;
  avg_ratio: number;
  evidence_count: number;
  confidence: number;
  updated_at: string;
}

export interface Funnel {
  totals: Record<"visit" | "signup" | "lead" | "purchase", number>;
  revenue: number;
  conversion: Record<string, number>;
  by_platform: ({ platform: string; revenue: number } & Record<string, number | string>)[];
  top_ideas: ({ idea_id: number; platform: string; revenue: number; title?: string } & Record<string, number | string>)[];
  published_posts: number;
  days: number;
}

export interface JobInfo {
  name: string;
  label: string;
  every_hours: number | null;
  last_run: JobRun | null;
  next_run: string | null;
}

export interface JobRun {
  id: number;
  job: string;
  status: "running" | "success" | "failed" | "skipped";
  message: string;
  /** One plain sentence about the result, when the server provides it. */
  summary?: string;
  stats: Record<string, unknown>;
  started_at: string;
  finished_at: string | null;
}

export interface SystemStatus {
  demo_mode: boolean;
  llm: { available: boolean; providers: string[] };
  connectors: Record<string, { mode: string; configured: boolean }>;
  embeddings: string;
  scheduler: boolean;
  env: string;
  /** App version from backend/app/version.py ("dev" when unknown). */
  version?: string;
}

export interface Snippet {
  tracking_key: string;
  snippet: string;
  /** False when the app runs only on this PC, so a website cannot send events to it. */
  reachable?: boolean;
  message?: string;
}
