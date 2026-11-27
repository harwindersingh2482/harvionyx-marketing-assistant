import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/login/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

import LoginPage from "@/app/login/page";
import PasswordCard from "@/components/PasswordCard";

function wrap(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("LoginPage password reset", () => {
  it("explains where the code comes from and resets with it", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign, pathname: "/login/" });
    const fetch = vi.fn()
      .mockResolvedValueOnce(json({ needs_setup: false, signup_open: false }))
      .mockResolvedValueOnce(json({ access_token: "reset-token" }));
    vi.stubGlobal("fetch", fetch);
    wrap(<LoginPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Forgot password?" }));
    expect(screen.getByText(/Get password reset code/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "me@example.com" } });
    fireEvent.change(screen.getByLabelText("Reset code"), { target: { value: "K7Q4-M2XD" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "longenough1" } });
    fireEvent.click(screen.getByRole("button", { name: "Save new password and sign in" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
    expect(fetch.mock.calls[1][0]).toMatch(/\/api\/auth\/reset$/);
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({
      email: "me@example.com", code: "K7Q4-M2XD", new_password: "longenough1",
    });
    expect(localStorage.getItem("hx_token")).toBe("reset-token");
  });

  it("tells a first-time user the account becomes the owner", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(json({ needs_setup: true, signup_open: true })));
    wrap(<LoginPage />);
    expect(await screen.findByText(/becomes the owner account/)).toBeInTheDocument();
    expect(screen.getByText(/At least 8 characters/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Forgot password?" })).not.toBeInTheDocument();
  });
});

describe("PasswordCard", () => {
  it("checks the two new passwords match before sending", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    render(<PasswordCard />);
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "oldpassword" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "newpassword1" } });
    fireEvent.change(screen.getByLabelText("Type the new password again"), { target: { value: "newpassword2" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("do not match");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("changes the password and shows the server error when it is wrong", async () => {
    localStorage.setItem("hx_token", "t");
    const fetch = vi.fn()
      .mockResolvedValueOnce(json({ detail: "Your current password is not right." }, 400))
      .mockResolvedValueOnce(json({ ok: true, access_token: "fresh-token" }));
    vi.stubGlobal("fetch", fetch);
    render(<PasswordCard />);
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "oldpassword" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "newpassword1" } });
    fireEvent.change(screen.getByLabelText("Type the new password again"), { target: { value: "newpassword1" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("current password is not right");
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Password changed");
    expect(fetch.mock.calls[1][0]).toMatch(/\/api\/auth\/change-password$/);
    expect(fetch.mock.calls[1][1].headers.Authorization).toBe("Bearer t");
    expect((screen.getByLabelText("Current password") as HTMLInputElement).value).toBe("");
    // the old session is signed out by the server, so the card keeps this one with the new token
    expect(localStorage.getItem("hx_token")).toBe("fresh-token");
  });
});
