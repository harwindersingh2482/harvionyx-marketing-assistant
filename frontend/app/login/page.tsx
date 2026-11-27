"use client";

import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { AppMark, CompanyLogo } from "@/components/Brand";
import { Button, ErrorBox, Loading } from "@/components/ui";
import { api, CONNECTION_ERROR, setToken } from "@/lib/api";

type Setup = { needs_setup: boolean; signup_open: boolean };
type Mode = "login" | "register" | "reset";

const RESET_HELP =
  "Right-click the Harvionyx icon near the clock (bottom-right of your screen) and choose " +
  "'Get password reset code'. Enter that code here with a new password.";

export default function LoginPage() {
  const setup = useQuery({ queryKey: ["setup"], queryFn: () => api<Setup>("/api/auth/setup", { auth: false }) });
  const [mode, setMode] = useState<Mode | null>(null);
  const [form, setForm] = useState({ name: "", email: "", password: "", workspace_name: "", code: "" });
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const current: Mode = mode ?? (setup.data?.needs_setup ? "register" : "login");
  const firstRun = Boolean(setup.data?.needs_setup);

  function go(next: Mode) {
    setError(null);
    setMode(next);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      let path = `/api/auth/${current}`;
      let body: Record<string, string>;
      if (current === "register") {
        body = { name: form.name, email: form.email, password: form.password, workspace_name: form.workspace_name };
      } else if (current === "reset") {
        body = { email: form.email, code: form.code, new_password: form.password };
        path = "/api/auth/reset";
      } else {
        body = { email: form.email, password: form.password };
      }
      const res = await api<{ access_token: string }>(path, { body, auth: false });
      setToken(res.access_token);
      window.location.assign(current === "register" ? "/settings/?welcome=1" : "/");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  const subtitle = current === "register"
    ? (firstRun ? "Welcome! Create your owner account to get started." : "Create a new account.")
    : current === "reset" ? "Choose a new password." : "Sign in to your workspace.";

  return (
    <div className="grid min-h-screen place-items-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 text-center">
          <CompanyLogo kind="lockup" className="mx-auto h-24 text-2xl" />
          <div className="mx-auto my-5 h-px w-16 bg-line" />
          <div className="flex items-center justify-center gap-2.5">
            <AppMark size={30} />
            <h1 className="text-xl font-semibold">Marketing Assistant</h1>
          </div>
          <p className="mt-1 text-sm text-ink-3">{subtitle}</p>
        </div>
        {setup.isLoading ? <Loading /> : setup.error ? (
          <ErrorBox error={new Error(CONNECTION_ERROR)} />
        ) : (
          <form onSubmit={submit} className="space-y-3 rounded-xl border border-line bg-panel p-5">
            {current === "register" && firstRun && (
              <p className="rounded-lg bg-panel-2 px-3 py-2 text-xs text-ink-2">
                This is the first account on this computer, so it becomes the owner account.
                You will use this email and password every time you sign in.
              </p>
            )}
            {current === "reset" && (
              <p className="rounded-lg bg-panel-2 px-3 py-2 text-xs text-ink-2">{RESET_HELP}</p>
            )}
            {current === "register" && (
              <>
                <div>
                  <label className="label" htmlFor="name">Your name</label>
                  <input id="name" className="input" value={form.name} onChange={set("name")} autoComplete="name" />
                </div>
                <div>
                  <label className="label" htmlFor="ws">Brand or workspace name</label>
                  <input id="ws" className="input" value={form.workspace_name} onChange={set("workspace_name")} placeholder="Harvionyx" />
                </div>
              </>
            )}
            <div>
              <label className="label" htmlFor="email">Email</label>
              <input id="email" type="email" required className="input" value={form.email} onChange={set("email")} autoComplete="email" />
            </div>
            {current === "reset" && (
              <div>
                <label className="label" htmlFor="code">Reset code</label>
                <input id="code" required className="input font-mono uppercase tracking-wider" value={form.code}
                  onChange={set("code")} placeholder="K7Q4-M2XD" autoComplete="one-time-code" spellCheck={false} />
              </div>
            )}
            <div>
              <label className="label" htmlFor="password">{current === "reset" ? "New password" : "Password"}</label>
              <input id="password" type={showPassword ? "text" : "password"} required
                minLength={current === "login" ? undefined : 8} className="input" value={form.password}
                onChange={set("password")} autoComplete={current === "login" ? "current-password" : "new-password"} />
              <div className="mt-1 flex items-center justify-between gap-2 text-xs text-ink-3">
                <span>{current === "login" ? "" : "At least 8 characters. Keep it somewhere safe."}</span>
                <label className="inline-flex cursor-pointer items-center gap-1.5">
                  <input type="checkbox" checked={showPassword} onChange={(e) => setShowPassword(e.target.checked)} />
                  Show password
                </label>
              </div>
            </div>
            <ErrorBox error={error} />
            <Button type="submit" variant="primary" busy={busy} className="w-full">
              {current === "register" ? "Create account" : current === "reset" ? "Save new password and sign in" : "Sign in"}
            </Button>
            {current === "login" && (
              <button type="button" className="w-full text-center text-xs text-ink-3 hover:underline" onClick={() => go("reset")}>
                Forgot password?
              </button>
            )}
            {current === "reset" && (
              <button type="button" className="w-full text-center text-xs text-ink-3 hover:underline" onClick={() => go("login")}>
                Back to sign in
              </button>
            )}
            {current !== "reset" && setup.data?.signup_open && !setup.data.needs_setup && (
              <button type="button" className="w-full text-center text-xs text-ink-3 hover:underline"
                onClick={() => go(current === "login" ? "register" : "login")}>
                {current === "login" ? "Create a new account" : "I already have an account"}
              </button>
            )}
          </form>
        )}
      </div>
    </div>
  );
}
