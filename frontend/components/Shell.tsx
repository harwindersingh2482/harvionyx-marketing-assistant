"use client";

import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  ChartColumn, FlaskConical, House, Lightbulb, LogOut, Menu as MenuIcon, Send, Settings, ShoppingBag, Sparkles,
  TrendingUp, Trophy, Users, X, type LucideIcon,
} from "lucide-react";
import { Suspense, useEffect, useState, type ReactNode } from "react";

import { api, getToken, setToken } from "@/lib/api";
import type { Action, Me, SystemStatus } from "@/lib/types";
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

const NAV_ICON: Record<string, LucideIcon> = {
  "/": House,
  "/top/": Trophy,
  "/actions/": Send,
  "/ideas/": Lightbulb,
  "/analytics/": ChartColumn,
  "/learnings/": FlaskConical,
  "/trends/": TrendingUp,
  "/competitors/": Users,
  "/commerce/": ShoppingBag,
  "/settings/": Settings,
};

/** Sidebar sections. Every NAV entry appears exactly once, in NAV order. */
const NAV_GROUPS: { title?: string; hrefs: string[] }[] = [
  { hrefs: ["/"] },
  { title: "Plan", hrefs: ["/top/", "/actions/", "/ideas/"] },
  { title: "Learn", hrefs: ["/analytics/", "/learnings/"] },
  { title: "Watch", hrefs: ["/trends/", "/competitors/", "/commerce/"] },
  { title: "Setup", hrefs: ["/settings/"] },
];

function AppFrame({ pathname, children }: { pathname: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/auth/me") });
  const status = useQuery({ queryKey: ["status"], queryFn: () => api<SystemStatus>("/api/system/status") });
  const pending = useQuery({
    queryKey: ["actions", "to_create,ready"],
    queryFn: () => api<Action[]>("/api/actions?status=to_create,ready"),
  });
  const pendingCount = pending.data?.length ?? 0;

  useEffect(() => setOpen(false), [pathname]);

  return (
    <div className="min-h-screen md:flex">
      <div className="sticky top-0 z-30 flex items-center justify-between border-b border-side-line bg-side/90 px-4 py-2.5 backdrop-blur md:hidden">
        <Brand />
        <button
          type="button"
          className="inline-flex min-h-11 min-w-11 items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium text-side-ink hover:bg-side-hover hover:text-side-ink-strong"
          aria-expanded={open}
          aria-controls="main-nav"
          aria-label={open ? "Close menu" : "Open menu"}
          onClick={() => setOpen(!open)}
        >
          {open ? <X aria-hidden size={18} /> : <MenuIcon aria-hidden size={18} />}
          Menu
        </button>
      </div>
      <aside
        id="main-nav"
        className={cx(
          "border-r border-side-line bg-side text-side-ink md:sticky md:top-0 md:flex md:h-screen md:w-64 md:shrink-0 md:flex-col",
          open ? "block" : "hidden md:flex",
        )}
      >
        <div className="hidden px-5 pb-3 pt-5 md:block"><Brand /></div>
        <nav className="flex-1 overflow-y-auto px-3 py-2" aria-label="Main">
          {NAV_GROUPS.map((g, gi) => (
            <div key={gi} className={gi ? "mt-4" : ""}>
              {g.title && (
                <div className="mb-1.5 px-3 text-[10.5px] font-semibold uppercase tracking-[0.12em] text-side-ink/70">{g.title}</div>
              )}
              <div className="space-y-0.5">
                {g.hrefs.map((href) => {
                  const item = NAV.find((n) => n.href === href)!;
                  const active = isActive(pathname, href);
                  const Icon = NAV_ICON[href];
                  return (
                    <Link
                      key={href}
                      href={href}
                      aria-current={active ? "page" : undefined}
                      className={cx(
                        "group relative flex items-center gap-3 rounded-xl px-3 py-[7px] text-sm transition-colors",
                        active
                          ? "bg-side-active font-semibold text-side-ink-strong"
                          : "hover:bg-side-hover hover:text-side-ink-strong",
                      )}
                    >
                      {active && <span aria-hidden className="bg-brand absolute inset-y-2 left-0 w-[3px] rounded-full" />}
                      <Icon
                        aria-hidden
                        size={17}
                        strokeWidth={active ? 2.2 : 1.8}
                        className={active ? "text-accent" : "text-side-ink/80 group-hover:text-side-ink-strong"}
                      />
                      <span className="flex-1 truncate">{item.label}</span>
                      {href === "/actions/" && pendingCount > 0 && (
                        <span aria-hidden title={`${pendingCount} waiting`} className="rounded-full bg-accent px-1.5 py-0.5 text-[10.5px] font-semibold leading-none text-accent-ink">
                          {pendingCount}
                        </span>
                      )}
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
        <div className="space-y-2.5 border-t border-side-line px-4 py-3.5 text-xs">
          {status.data?.demo_mode && (
            <div className="flex items-center gap-2 rounded-lg bg-warn-soft px-2.5 py-1.5 font-medium text-warn">
              <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-warn" />
              Demo mode: sample data
            </div>
          )}
          {status.data && !status.data.llm.available && (
            <div className="rounded-xl border border-accent-line bg-accent-soft px-3 py-2.5 text-side-ink">
              <div className="mb-1 flex items-center gap-1.5 font-semibold text-side-ink-strong">
                <Sparkles aria-hidden size={13} className="text-accent" /> No AI key yet
              </div>
              Posts are basic drafts. <Link href="/settings/#api-keys" className="font-medium text-accent underline-offset-2 hover:underline">Add one</Link>
            </div>
          )}
          <div className="flex items-center gap-3">
            <div aria-hidden className="bg-brand grid h-9 w-9 shrink-0 place-items-center rounded-full text-sm font-semibold text-white">
              {(me.data?.user.name || me.data?.workspace.name || "?").trim().charAt(0).toUpperCase()}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-[13px] font-semibold text-side-ink-strong">{me.data?.workspace.name ?? "…"}</div>
              <div className="truncate text-side-ink">{me.data?.user.email}</div>
            </div>
            <button
              type="button"
              title="Sign out"
              className="grid h-9 w-9 shrink-0 place-items-center rounded-lg text-side-ink hover:bg-side-hover hover:text-side-ink-strong"
              onClick={() => { setToken(null); window.location.assign("/login/"); }}
            >
              <LogOut aria-hidden size={16} />
              <span className="sr-only">Sign out</span>
            </button>
          </div>
          {status.data?.version && <div className="text-[11px] text-side-ink/80" data-testid="app-version">{versionText(status.data.version)}</div>}
        </div>
      </aside>
      <main className="min-w-0 flex-1 px-4 py-6 md:px-10 md:py-9">
        <div key={pathname} className="animate-rise mx-auto max-w-6xl">
          <Suspense fallback={<Loading />}>{children}</Suspense>
        </div>
      </main>
    </div>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-3">
      <AppMark size={36} className="rounded-[10px] shadow-pop" />
      <div className="min-w-0 leading-tight">
        <div className="text-[14px] font-semibold tracking-tight text-side-ink-strong">Marketing Assistant</div>
        <div className="mt-1 flex items-center gap-1.5 text-[10px] text-side-ink">
          <span>by</span>
          <CompanyLogo kind="mark" className="h-[13px] text-[10px]" />
          <CompanyLogo kind="wordmark" className="h-[9px] text-[10px]" />
        </div>
      </div>
    </div>
  );
}
