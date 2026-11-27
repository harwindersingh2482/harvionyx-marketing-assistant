"use client";

import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, useEffect, useState, type ReactNode } from "react";

import { api, getToken, setToken } from "@/lib/api";
import type { Me, SystemStatus } from "@/lib/types";
import { AppMark, CompanyLogo } from "./Brand";
import { cx, Loading } from "./ui";

/**
 * Sidebar, in the order of the daily workflow. Each label is also the page's title,
 * so the owner always sees the same name in both places.
 */
export const NAV = [
  { href: "/", label: "Home" },
  { href: "/top/", label: "Top 10 ideas" },
  { href: "/actions/", label: "To publish" },
  { href: "/ideas/", label: "All ideas" },
  { href: "/analytics/", label: "Results" },
  { href: "/learnings/", label: "What worked" },
  { href: "/trends/", label: "Trends" },
  { href: "/competitors/", label: "Competitors" },
  { href: "/commerce/", label: "Sales tracking" },
  { href: "/settings/", label: "Settings" },
] as const;

/** Page title for a route, taken from NAV so titles and sidebar never drift apart. */
export function navLabel(href: string): string {
  return NAV.find((n) => n.href === href)?.label ?? "";
}

export function isActive(pathname: string, href: string): boolean {
  const p = pathname.endsWith("/") ? pathname : `${pathname}/`;
  return href === "/" ? p === "/" : p.startsWith(href);
}

/** "Version 1.2.0"; "dev" builds say so plainly. */
export function versionText(version: string | null | undefined): string {
  if (!version) return "";
  return version === "dev" ? "Version: development build" : `Version ${version.replace(/^v/i, "")}`;
}

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() => new QueryClient({
    defaultOptions: { queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false } },
  }));
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const isLogin = pathname.startsWith("/login");

  useEffect(() => {
    if (!isLogin && !getToken()) router.replace("/login/");
    else setReady(true);
  }, [isLogin, router]);

  if (isLogin) return <Suspense fallback={<Loading />}>{children}</Suspense>;
  if (!ready) return <div className="p-8"><Loading /></div>;
  return <AppFrame pathname={pathname}>{children}</AppFrame>;
}

function AppFrame({ pathname, children }: { pathname: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/auth/me") });
  const status = useQuery({ queryKey: ["status"], queryFn: () => api<SystemStatus>("/api/system/status") });

  useEffect(() => setOpen(false), [pathname]);

  return (
    <div className="min-h-screen md:flex">
      <div className="flex items-center justify-between border-b border-line bg-side px-4 py-2 md:hidden">
        <Brand />
        <button
          type="button"
          className="inline-flex min-h-11 min-w-11 items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium text-side-ink hover:bg-white/10"
          aria-expanded={open}
          aria-controls="main-nav"
          aria-label={open ? "Close menu" : "Open menu"}
          onClick={() => setOpen(!open)}
        >
          <svg aria-hidden width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            {open ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}
          </svg>
          Menu
        </button>
      </div>
      <aside
        id="main-nav"
        className={cx(
          "bg-side text-side-ink md:sticky md:top-0 md:flex md:h-screen md:w-60 md:shrink-0 md:flex-col",
          open ? "block" : "hidden md:flex",
        )}
      >
        <div className="hidden px-5 py-5 md:block"><Brand /></div>
        <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 py-2" aria-label="Main">
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              aria-current={isActive(pathname, n.href) ? "page" : undefined}
              className={cx(
                "block rounded-md px-3 py-2 text-sm",
                isActive(pathname, n.href) ? "bg-white/10 font-medium text-white" : "hover:bg-white/5 hover:text-white",
              )}
            >
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="border-t border-white/10 px-5 py-4 text-xs">
          {status.data?.demo_mode && <div className="mb-2 rounded bg-warn/20 px-2 py-1 text-warn">Demo mode: sample data</div>}
          {status.data && !status.data.llm.available && (
            <div className="mb-2 text-side-ink">
              No AI key yet: posts are basic drafts. <Link href="/settings/#api-keys" className="underline">Add one</Link>
            </div>
          )}
          <div className="truncate text-white">{me.data?.workspace.name ?? "…"}</div>
          <div className="truncate text-side-ink">{me.data?.user.email}</div>
          <button
            className="mt-2 text-side-ink underline-offset-2 hover:underline"
            onClick={() => { setToken(null); window.location.assign("/login/"); }}
          >
            Sign out
          </button>
          {status.data?.version && <div className="mt-3 text-side-ink" data-testid="app-version">{versionText(status.data.version)}</div>}
        </div>
      </aside>
      <main className="min-w-0 flex-1 px-4 py-6 md:px-8 md:py-8">
        <div className="mx-auto max-w-6xl">
          <Suspense fallback={<Loading />}>{children}</Suspense>
        </div>
      </main>
    </div>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5">
      <AppMark size={34} />
      <div className="min-w-0 leading-tight">
        <div className="text-sm font-semibold text-white">Marketing Assistant</div>
        <div className="mt-1 flex items-center gap-1.5 text-[10px] text-side-ink">
          <span>by</span>
          <CompanyLogo kind="wordmark" tone="white" className="h-[10px] text-[10px]" />
        </div>
      </div>
    </div>
  );
}
