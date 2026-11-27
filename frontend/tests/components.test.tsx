import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

import LoginPage from "@/app/login/page";
import { IdeaRow } from "@/components/IdeaRow";
import { isActive } from "@/components/Shell";
import { Badge, CopyButton, ErrorBox } from "@/components/ui";
import type { Idea } from "@/lib/types";

function wrap(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const idea: Idea = {
  id: 7, title: "GTA 6 launch lessons for SaaS marketers", description: "", source: "trend_fusion", source_url: "",
  author: "", views: 0, ai_summary: "", angles: [], target_platforms: ["linkedin", "youtube"], scores: {},
  priority_score: 81.6, scored_by: "heuristic", status: "scored", expires_at: null, created_at: "2026-11-20T00:00:00Z",
  past_evidence: [{
    action_id: 1, title: "x", platform: "linkedin", format: "text_post", label: "flop", ratio: 0.4,
    similarity: 0.7, published_url: "https://www.linkedin.com/x", published_at: null, repeat: false,
  }],
};

describe("navigation", () => {
  it("marks the active section", () => {
    expect(isActive("/", "/")).toBe(true);
    expect(isActive("/ideas", "/")).toBe(false);
    expect(isActive("/ideas", "/ideas/")).toBe(true);
    expect(isActive("/ideas/", "/ideas/")).toBe(true);
    expect(isActive("/top/", "/trends/")).toBe(false);
  });
});

describe("IdeaRow", () => {
  it("shows score, source, platforms and past-performance warning", () => {
    render(<ul><IdeaRow idea={idea} rank={1} /></ul>);
    expect(screen.getByText(idea.title)).toBeInTheDocument();
    expect(screen.getByText("82")).toBeInTheDocument();
    expect(screen.getByText("Trend idea")).toBeInTheDocument();
    expect(screen.getByText("score /100")).toBeInTheDocument();
    expect(screen.getByText("A similar post flopped")).toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveAttribute("href", expect.stringMatching(/^\/ideas\/?\?id=7$/));
  });
});

describe("ui primitives", () => {
  it("renders errors and badges", () => {
    render(<><ErrorBox error={new Error("Boom")} /><Badge tone="good">ok</Badge></>);
    expect(screen.getByRole("alert")).toHaveTextContent("Boom");
  });

  it("copies text to the clipboard", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<CopyButton text="hello" />);
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Copied" })).toBeInTheDocument());
    expect(writeText).toHaveBeenCalledWith("hello");
  });
});

describe("LoginPage", () => {
  it("shows owner setup on a fresh install and stores the token", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign, pathname: "/login/" });
    const fetch = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ needs_setup: true, signup_open: true })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ access_token: "new-token" }), { status: 201 }));
    vi.stubGlobal("fetch", fetch);
    wrap(<LoginPage />);
    expect(await screen.findByRole("button", { name: "Create account" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "me@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "longenough1" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/settings/?welcome=1"));
    expect(fetch.mock.calls[1][0]).toMatch(/\/api\/auth\/register$/);
    expect(localStorage.getItem("hx_token")).toBe("new-token");
  });

  it("shows the backend error on a wrong password", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ needs_setup: false, signup_open: false })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Wrong email or password" }), { status: 401 })));
    wrap(<LoginPage />);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "me@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrongpass" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong email or password");
    expect(screen.queryByText("Create a new account")).not.toBeInTheDocument();
  });
});
