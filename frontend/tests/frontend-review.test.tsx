import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/settings/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

import SettingsPage from "@/app/settings/page";
import { similarPostText } from "@/components/IdeaRow";
import { CONNECTION_ERROR } from "@/lib/api";
import { ACTION_STATUS_LABEL } from "@/lib/format";
import { jobResult, lastRunNote } from "@/lib/jobs";
import type { JobRun, Profile } from "@/lib/types";

const run = (over: Partial<JobRun>): JobRun => ({
  id: 1, job: "trends", status: "success", message: "", stats: {}, started_at: "2026-11-27T10:00:00Z", finished_at: null, ...over,
});

describe("job results use what the server really sends", () => {
  it("reads a success summary from message or stats.summary", () => {
    // The scheduler stores its plain summary in `message` and repeats it in `stats.summary`.
    expect(jobResult("news", run({ message: "Found 3 new news stories." })).text).toBe("Found 3 new news stories.");
    expect(jobResult("news", run({ stats: { summary: "No new news stories.", collect: { created: 0 } } })).text)
      .toBe("No new news stories.");
  });

  it("explains how to find competitors when nothing could be searched, even with a server summary", () => {
    const r = jobResult("competitor_discovery",
      run({ message: "No possible competitors found this time.", stats: { new: 0, candidates: 0 } }));
    expect(r.text).toMatch(/API keys/);
    expect(r.tone).toBe("neutral");
    const found = jobResult("competitor_discovery",
      run({ message: "Looked at 4 possible competitors and added 2 new ones.", stats: { new: 2, candidates: 4 } }));
    expect(found).toEqual({ tone: "good", text: "Looked at 4 possible competitors and added 2 new ones." });
  });

  it("keeps plain failure reasons and hides technical ones", () => {
    expect(jobResult("news", run({ status: "failed", message: "The app was closed while this was running." })).text)
      .toBe("The app was closed while this was running.");
    expect(jobResult("news", run({ status: "failed", message: "Stopped with an error: HTTPStatusError: 500 for url" })).text)
      .toBe("Reading news didn't work this time. Please try again in a minute.");
    expect(jobResult("news", run({ status: "failed", message: "Stopped with an error: the news site did not answer" })).text)
      .toBe("Reading news didn't work this time. Please try again in a minute. Details: the news site did not answer");
    expect(lastRunNote({ name: "trends", last_run: run({ status: "skipped", message: "This is already running." }) }))
      .toBe("This is already running.");
  });
});

describe("plain wording", () => {
  it("names similar past posts in full sentences", () => {
    expect(similarPostText("worked")).toBe("A similar post worked");
    expect(similarPostText("flop")).toBe("A similar post flopped");
    expect(similarPostText("average")).toBe("A similar post did about average");
  });

  it("does not promise visuals for text posts, and says how to restart the app", () => {
    expect(ACTION_STATUS_LABEL.to_create).toBe("Draft");
    expect(CONNECTION_ERROR).toMatch(/near the clock/); expect(CONNECTION_ERROR).toMatch(/Start menu or desktop/);
  });
});

describe("Settings page", () => {
  const profile: Profile = {
    brand_name: "Harvionyx", niche: "AI tools", offerings: "", audience: "", keywords: [], target_countries: ["GLOBAL"],
    tone: "", avoid_topics: [], platforms: ["linkedin"], rss_feeds: [], website_url: "https://harvionyx.com",
    own_youtube_channel: "", own_instagram_username: "", scoring_weights: {}, default_weights: {},
  };

  function setup(putProfile: () => Response) {
    let current: unknown = profile;
    const fn = vi.fn(async (url: string, init?: RequestInit) => {
      const path = String(url).replace(/^https?:\/\/[^/]+/, "").split("?")[0];
      if (path === "/api/profile" && init?.method === "PUT") {
        const res = putProfile();
        current = await res.clone().json();
        return res;
      }
      const bodies: Record<string, unknown> = {
        "/api/profile": current, "/api/system/keys": { path: "x", items: [] }, "/api/jobs": { jobs: [] },
      };
      const body = bodies[path];
      return body === undefined
        ? new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 })
        : new Response(JSON.stringify(body), { status: 200 });
    });
    vi.stubGlobal("fetch", fn);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrap = (ui: ReactNode) => render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
    wrap(<SettingsPage />);
    return fn;
  }

  it("shows the password card", async () => {
    setup(() => new Response("{}"));
    expect(await screen.findByRole("button", { name: "Change password" })).toBeInTheDocument();
  });

  it("shows 'Saved' straight after saving, with no 'not saved' flash", async () => {
    setup(() => new Response(JSON.stringify({ ...profile, niche: "Bakery" }), { status: 200 }));
    fireEvent.change(await screen.findByLabelText("Niche"), { target: { value: "Bakery" } });
    expect(screen.getByText("You have changes that are not saved yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
    await waitFor(() => expect(screen.getByText("Saved", { exact: true })).toBeInTheDocument());
    expect(screen.queryByText("You have changes that are not saved yet")).not.toBeInTheDocument();
  });
});
