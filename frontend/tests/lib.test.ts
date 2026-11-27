import { describe, expect, it, vi } from "vitest";

import { api, ApiError, CONNECTION_ERROR, errorMessage, getToken, setToken } from "@/lib/api";
import { ago, compact, pct, postText, titleCase } from "@/lib/format";
import { splitList, toForm, toPayload } from "@/lib/profile";
import type { Profile } from "@/lib/types";

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn().mockResolvedValue(new Response(body === null ? null : JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("api client", () => {
  it("sends the bearer token and JSON body", async () => {
    setToken("tok-123");
    const fetch = mockFetch(200, { ok: true });
    await expect(api("/api/ideas", { method: "POST", body: { title: "x" } })).resolves.toEqual({ ok: true });
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/ideas");
    expect(init.headers.Authorization).toBe("Bearer tok-123");
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(JSON.parse(init.body)).toEqual({ title: "x" });
  });

  it("skips the token for public calls", async () => {
    setToken("tok-123");
    const fetch = mockFetch(200, {});
    await api("/api/auth/setup", { auth: false });
    expect(fetch.mock.calls[0][1].headers.Authorization).toBeUndefined();
  });

  it("turns FastAPI validation errors into one sentence", async () => {
    mockFetch(422, { detail: [{ loc: ["body", "target_countries"], msg: "Value error, 'India' is not GLOBAL" }] });
    const err = (await api("/api/profile", { method: "PUT", body: {} }).catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.message).toBe("target_countries: 'India' is not GLOBAL");
  });

  it("clears the token on 401", async () => {
    setToken("expired");
    mockFetch(401, { detail: "Invalid token" });
    await expect(api("/api/auth/me")).rejects.toThrow("Invalid token");
    expect(getToken()).toBeNull();
  });

  it("reports an unreachable backend clearly", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api("/health")).rejects.toThrow(CONNECTION_ERROR);
  });

  it("handles 204 and plain-text errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
    await expect(api("/api/competitors/1", { method: "DELETE" })).resolves.toBeUndefined();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("Bad gateway", { status: 502 })));
    await expect(api("/x")).rejects.toThrow("Something went wrong inside the app (error 502). Please try again in a minute.");
    expect(errorMessage({ detail: "Nope" }, "f")).toBe("Nope");
  });
});

describe("format helpers", () => {
  it("formats numbers and time", () => {
    expect(compact(1530)).toBe("1.5K");
    expect(compact(null)).toBe("–");
    expect(pct(2.345)).toBe("+2.3%");
    expect(pct(-1)).toBe("-1.0%");
    const now = new Date("2026-11-20T12:00:00Z");
    expect(ago("2026-11-20T09:00:00Z", now)).toBe("3h ago");
    expect(ago("2026-11-22T12:00:00Z", now)).toBe("in 2d");
    expect(titleCase("long_video")).toBe("Long Video");
    expect(titleCase("linkedin")).toBe("LinkedIn");
    expect(titleCase("youtube_short")).toBe("YouTube Short");
  });

  it("builds paste-ready post text", () => {
    const text = postText({ hook: "Hook", body: "Body", cta: "Visit https://x.co", hashtags: ["ai", "#automation"] });
    expect(text).toBe("Hook\n\nBody\n\nVisit https://x.co\n\n#ai #automation");
  });
});

describe("profile form mapping", () => {
  const profile: Profile = {
    brand_name: "Harvionyx", niche: "AI", offerings: "", audience: "", keywords: ["a", "b"],
    target_countries: ["GLOBAL"], tone: "", avoid_topics: [], platforms: ["linkedin"], rss_feeds: ["https://f.co/rss"],
    website_url: "", own_youtube_channel: "", own_instagram_username: "",
    scoring_weights: { relevance: 0.5 }, default_weights: { relevance: 0.25, freshness: 0.1 },
  };

  it("round-trips and normalises lists", () => {
    const form = toForm(profile);
    expect(form.keywords).toBe("a, b");
    expect(form.weights).toEqual({ relevance: "0.5", freshness: "0.1" });
    const payload = toPayload({ ...form, target_countries: "us, gb", keywords: "x,\n y ,," });
    expect(payload.target_countries).toEqual(["US", "GB"]);
    expect(payload.keywords).toEqual(["x", "y"]);
    expect(payload.scoring_weights).toEqual({ relevance: 0.5, freshness: 0.1 });
    expect(toPayload({ ...form, target_countries: " " }).target_countries).toEqual(["GLOBAL"]);
    expect(splitList("a\nb, c")).toEqual(["a", "b", "c"]);
  });
});
