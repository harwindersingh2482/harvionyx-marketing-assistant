import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

import CommercePage from "@/app/commerce/page";
import SettingsPage from "@/app/settings/page";
import { NAV, navLabel, Shell, versionText } from "@/components/Shell";
import { missingSetup, StartHere } from "@/components/StartHere";
import { ErrorBox, JobNotice } from "@/components/ui";
import { ApiError, CONNECTION_ERROR, friendlyError, setToken, statusMessage } from "@/lib/api";
import {
  dueText, everyLabel, expiresText, groupLabel, scoredBy, shortDate, trendReason, vsUsual, writtenBy,
} from "@/lib/format";
import { discoverJobs, summarise } from "@/lib/hooks";
import { jobResult, lastRunNote, removeKeyPrompt } from "@/lib/jobs";
import { isDirty, toForm, weightsPayload } from "@/lib/profile";
import type { JobRun, Profile } from "@/lib/types";

function wrap(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

/** Answer each API path with a JSON body (unknown paths get a 404). */
function routeFetch(routes: Record<string, unknown>) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url).replace(/^https?:\/\/[^/]+/, "").split("?")[0];
    const key = `${init?.method ?? "GET"} ${path}`;
    const body = key in routes ? routes[key] : routes[path];
    if (body === undefined) return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
    return new Response(JSON.stringify(body), { status: 200 });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

const profile: Profile = {
  brand_name: "Harvionyx", niche: "AI tools", offerings: "", audience: "", keywords: [], target_countries: ["GLOBAL"],
  tone: "", avoid_topics: [], platforms: ["linkedin"], rss_feeds: [], website_url: "https://harvionyx.com",
  own_youtube_channel: "", own_instagram_username: "",
  scoring_weights: {}, default_weights: { relevance: 0.25, freshness: 0.1 },
};

const run = (over: Partial<JobRun>): JobRun => ({
  id: 1, job: "trends", status: "success", message: "", stats: {}, started_at: "2026-11-27T10:00:00Z", finished_at: null, ...over,
});

describe("error messages for the owner", () => {
  it("never shows 'Failed to fetch', raw JSON or an empty sentence", () => {
    expect(friendlyError(new TypeError("Failed to fetch"))).toBe(CONNECTION_ERROR);
    expect(friendlyError(new Error("NetworkError when attempting to fetch resource."))).toBe(CONNECTION_ERROR);
    expect(friendlyError(new ApiError(0, "whatever"))).toBe(CONNECTION_ERROR);
    expect(friendlyError(new ApiError(500, '{"detail":"boom"}'))).toBe(statusMessage(500));
    expect(friendlyError(new ApiError(502, "<html>Bad gateway</html>"))).toMatch(/Something went wrong inside the app/);
    expect(friendlyError(new ApiError(404, "Idea not found"))).toBe("Idea not found");
    expect(friendlyError(new Error("Traceback (most recent call last): ..."))).toBe("Something went wrong. Please try again.");
    expect(friendlyError(new Error(""))).toBe("Something went wrong. Please try again.");
    expect(friendlyError(null)).toBe("");
    expect(CONNECTION_ERROR).not.toMatch(/backend|fetch|localhost|127\.0\.0\.1/i);
  });

  it("maps HTTP statuses to plain sentences", () => {
    expect(statusMessage(401)).toBe("Please sign in again.");
    expect(statusMessage(429)).toMatch(/wait a few minutes/); expect(statusMessage(503)).toMatch(/busy/);
    expect(statusMessage(418)).toBe("That didn't work (error 418). Please try again.");
  });

  it("ErrorBox shows the friendly text", () => {
    render(<ErrorBox error={new TypeError("Failed to fetch")} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Can't reach the Harvionyx app");
  });
});

describe("app version", () => {
  it("formats the version text", () => {
    expect(versionText("1.2.0")).toBe("Version 1.2.0");
    expect(versionText("v2.0.1")).toBe("Version 2.0.1");
    expect(versionText("dev")).toBe("Version: development build");
    expect(versionText(undefined)).toBe("");
  });

  it("shows the version from /api/system/status in the sidebar", async () => {
    setToken("tok");
    routeFetch({
      "/api/auth/me": { user: { id: 1, email: "me@example.com", name: "Me" }, workspace: { id: 1, name: "Harvionyx", plan: "free", plan_name: "Free", features: [], limits: {} } },
      "/api/system/status": { demo_mode: false, llm: { available: true, providers: ["groq"] }, connectors: {}, embeddings: "hash", scheduler: true, env: "desktop", version: "1.4.2" },
    });
    wrap(<Shell><p>page</p></Shell>);
    expect(await screen.findByTestId("app-version")).toHaveTextContent("Version 1.4.2");
  });
});

describe("navigation names", () => {
  it("follows the daily workflow and gives every page one name", () => {
    expect(NAV.map((n) => n.label)).toEqual([
      "Home", "Top 10 ideas", "To publish", "All ideas", "Results", "What worked", "Trends", "Competitors", "Sales tracking", "Settings",
    ]);
    expect(navLabel("/commerce/")).toBe("Sales tracking");
    expect(navLabel("/nope/")).toBe("");
  });
});

describe("Start here checklist", () => {
  it("names what is missing and links to Settings", () => {
    expect(missingSetup(profile)).toEqual([]);
    expect(missingSetup({ ...profile, website_url: " " })).toHaveLength(1);
    render(<StartHere profile={{ ...profile, niche: "", website_url: "" }} />);
    expect(screen.getByText(/Your niche/)).toBeInTheDocument();
    expect(screen.getByText(/Your website/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Settings" })).toHaveAttribute("href", expect.stringMatching(/^\/settings\/?$/));
  });

  it("is hidden when niche and website are set", () => {
    const { container } = render(<StartHere profile={profile} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("job results", () => {
  it("uses the server summary first, then counts", () => {
    expect(jobResult("trends", run({ summary: "Found 3 trends." })).text).toBe("Found 3 trends.");
    const r = jobResult("trends", run({ stats: { collect: { created: 2 }, fusion: { ideas: 1 } } }));
    expect(r).toEqual({ tone: "good", text: "Found 2 new trends and made 1 new idea." });
    expect(jobResult("competitor_discovery", run({ job: "competitor_discovery", stats: { new: 0, candidates: 0 } })).text)
      .toMatch(/add competitors by hand/);
    expect(jobResult("learning_ideas", run({ stats: { ideas: { created: 0 } } })).tone).toBe("neutral");
    expect(jobResult("news", run({ status: "skipped", message: "already running" })).text).toMatch(/already running/);
    expect(jobResult("news", run({ status: "failed" })).tone).toBe("bad");
  });

  it("JobNotice shows the result and hides failures (ErrorBox shows those)", () => {
    const { rerender } = render(<JobNotice job="score" run={run({ job: "score", stats: { scored: 4 } })} />);
    expect(screen.getByRole("status")).toHaveTextContent("Ranked 4 new ideas.");
    rerender(<JobNotice job="score" run={run({ status: "failed" })} />);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("explains a run that did not finish", () => {
    expect(lastRunNote({ name: "news", last_run: run({ status: "success" }) })).toBe("");
    expect(lastRunNote({ name: "news", last_run: run({ status: "failed", summary: "News sites did not answer." }) }))
      .toBe("News sites did not answer.");
    expect(lastRunNote({ name: "news", last_run: run({ status: "failed", message: '{"error": 1}' }) }))
      .toBe("Reading news didn't work this time. Please try again in a minute.");
  });

  it("'Find new ideas now' finds competitors first when there are none and always ranks last", () => {
    expect(discoverJobs(true)).toEqual(["competitor_discovery", "trends", "news", "competitor_monitor", "score"]);
    expect(discoverJobs(false).at(-1)).toBe("score");
    expect(summarise(["a", "b"], 3, []).text).toBe("Done. 3 new ideas found.");
    expect(summarise(["trends", "b"], 0, ["trends"]).text).toMatch(/Some steps didn't finish: Checking world trends/);
    expect(summarise(["a"], 0, ["a"], "boom").tone).toBe("bad");
  });
});

describe("plain labels and units", () => {
  it("formats owner-facing values", () => {
    expect(writtenBy("template")).toMatch(/Basic draft/);
    expect(writtenBy("groq:llama")).toBe("Written by AI");
    expect(scoredBy("heuristic")).toBe("Basic ranking (no AI key)");
    expect(vsUsual(2.14)).toBe("2.1× your usual");
    expect(everyLabel(24)).toBe("Daily");
    expect(everyLabel(168)).toBe("Weekly");
    expect(everyLabel(6)).toBe("Every 6 hours");
    expect(everyLabel(null)).toBe("After each scan");
    expect(groupLabel("linkedin:text_post")).toBe("LinkedIn · Text post");
    expect(shortDate("2026-11-23")).toBe("23 Nov");
    expect(trendReason("sensitive topic (war)")).toBe('sensitive topic: "war"');
    const now = new Date("2026-11-27T12:00:00Z");
    expect(expiresText("2026-11-27T09:00:00Z", now)).toBe("expired");
    expect(dueText("2026-11-27T09:00:00Z", now)).toBe("overdue");
    expect(dueText("2026-11-29T12:00:00Z", now)).toBe("due in 2d");
  });
});

describe("Settings", () => {
  it("never turns a blank weight into 0", () => {
    expect(weightsPayload({ relevance: "", freshness: "0", engagement: "abc", commercial: "0.3" }))
      .toEqual({ freshness: 0, commercial: 0.3 });
    const form = toForm(profile);
    expect(isDirty(form, profile)).toBe(false);
    expect(isDirty({ ...form, niche: "Something else" }, profile)).toBe(true);
  });

  it("asks before removing a saved key", async () => {
    const fetch = routeFetch({
      "/api/profile": profile,
      "/api/system/status": { demo_mode: false, llm: { available: false, providers: [] }, connectors: {}, embeddings: "hash", scheduler: true, env: "desktop", version: "dev" },
      "/api/auth/me": { user: { id: 1, email: "a@b.c", name: "" }, workspace: { id: 1, name: "W", plan: "free", plan_name: "Free", features: [], limits: {} } },
      "/api/jobs": { jobs: [] },
      "GET /api/system/keys": { path: "C:\\data\\.env", items: [{ name: "GROQ_API_KEY", label: "Groq API key", group: "AI writer", help: "", secret: true, set: true, source: "app", preview: "••••1234" }] },
      "PUT /api/system/keys": { path: "C:\\data\\.env", items: [] },
    });
    const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true);
    vi.stubGlobal("confirm", confirm);
    wrap(<SettingsPage />);
    const remove = await screen.findByRole("button", { name: "Remove Groq API key" });
    fireEvent.click(remove);
    expect(confirm).toHaveBeenCalledWith(removeKeyPrompt("Groq API key"));
    expect(fetch.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(false);
    fireEvent.click(remove);
    await waitFor(() => expect(fetch.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(true));
    const put = fetch.mock.calls.find(([, init]) => init?.method === "PUT")!;
    expect(JSON.parse(String(put[1]!.body))).toEqual({ values: { GROQ_API_KEY: "" } });
    expect(await screen.findByText("Groq API key removed.")).toBeInTheDocument();
    expect(await screen.findByTestId("settings-version")).toHaveTextContent("development build");
  });

  it("warns about unsaved profile changes", async () => {
    routeFetch({ "/api/profile": profile, "/api/system/keys": { path: "x", items: [] }, "/api/jobs": { jobs: [] } });
    wrap(<SettingsPage />);
    fireEvent.change(await screen.findByLabelText("Niche"), { target: { value: "Bakery" } });
    expect(screen.getByText("You have changes that are not saved yet")).toBeInTheDocument();
    const ev = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(ev);
    expect(ev.defaultPrevented).toBe(true);
  });
});

describe("Sales tracking page", () => {
  it("explains that website tracking needs the internet instead of offering a 127.0.0.1 snippet", async () => {
    routeFetch({
      "/api/commerce/funnel": { totals: { visit: 0, signup: 0, lead: 0, purchase: 0 }, revenue: 0, conversion: {}, by_platform: [], top_ideas: [], published_posts: 0, days: 90 },
      "/api/commerce/snippet": { tracking_key: "k", snippet: "<script>var API='http://127.0.0.1:8765/t/event'</script>", reachable: false, message: "Website tracking is optional. Right now the app runs only on this PC." },
    });
    wrap(<CommercePage />);
    expect(await screen.findByTestId("tracking-unreachable")).toHaveTextContent("only on this PC");
    expect(screen.queryByText(/127\.0\.0\.1/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copy code" })).not.toBeInTheDocument();
    expect(screen.getByText("Nothing tracked yet.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show the code anyway" }));
    expect(screen.getByText(/127\.0\.0\.1/)).toBeInTheDocument();
  });

  it("shows idea titles, not numbers", async () => {
    routeFetch({
      "/api/commerce/funnel": { totals: { visit: 5, signup: 1, lead: 0, purchase: 1 }, revenue: 49, conversion: { visit_to_signup: 20, signup_to_purchase: 100 }, by_platform: [], top_ideas: [{ idea_id: 12, platform: "linkedin", revenue: 49, visit: 5, title: "AI onboarding lessons" }], published_posts: 1, days: 90 },
      "/api/commerce/snippet": { tracking_key: "k", snippet: "<script></script>", reachable: true, message: "" },
    });
    wrap(<CommercePage />);
    expect(await screen.findByText("AI onboarding lessons · LinkedIn")).toBeInTheDocument();
    expect(screen.queryByText(/Idea #12/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy code" })).toBeInTheDocument();
  });
});
