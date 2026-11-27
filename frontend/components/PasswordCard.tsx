"use client";

import { useState, type FormEvent } from "react";

import { Button, Card, ErrorBox } from "@/components/ui";
import { api, setToken } from "@/lib/api";

/** Settings card: change the sign-in password (needs the current one). */
export default function PasswordCard() {
  const [form, setForm] = useState({ current: "", next: "", confirm: "" });
  const [show, setShow] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => {
    setDone(false);
    setForm({ ...form, [k]: e.target.value });
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setDone(false);
    if (form.next.length < 8) {
      setError(new Error("Your new password needs at least 8 characters."));
      return;
    }
    if (form.next !== form.confirm) {
      setError(new Error("The two new passwords do not match. Please type them again."));
      return;
    }
    setBusy(true);
    try {
      const res = await api<{ access_token?: string }>("/api/auth/change-password", {
        body: { current_password: form.current, new_password: form.next },
      });
      // The new password signs out older sessions, so keep this one with the fresh token.
      if (res?.access_token) setToken(res.access_token);
      setForm({ current: "", next: "", confirm: "" });
      setDone(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const type = show ? "text" : "password";
  return (
    <Card title="Password">
      <form onSubmit={submit} className="space-y-3">
        <p className="text-xs text-ink-3">Change the password you use to sign in. It needs at least 8 characters.</p>
        <div>
          <label className="label" htmlFor="pw-current">Current password</label>
          <input id="pw-current" type={type} required className="input" value={form.current}
            onChange={set("current")} autoComplete="current-password" />
        </div>
        <div>
          <label className="label" htmlFor="pw-new">New password</label>
          <input id="pw-new" type={type} required minLength={8} className="input" value={form.next}
            onChange={set("next")} autoComplete="new-password" />
        </div>
        <div>
          <label className="label" htmlFor="pw-confirm">Type the new password again</label>
          <input id="pw-confirm" type={type} required minLength={8} className="input" value={form.confirm}
            onChange={set("confirm")} autoComplete="new-password" />
        </div>
        <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink-3">
          <input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} />
          Show passwords
        </label>
        <ErrorBox error={error} />
        {done && (
          <p role="status" className="rounded-lg bg-good-soft px-3 py-2 text-sm text-good">
            Password changed. Use the new password next time you sign in.
          </p>
        )}
        <Button type="submit" variant="primary" busy={busy}>Change password</Button>
      </form>
    </Card>
  );
}
