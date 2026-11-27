"use client";

import { useEffect, useId, useRef, useState } from "react";

import { cx } from "@/components/ui";

/** Product mark for Marketing Assistant: rising slanted bars + growth swoosh (same shapes as app/icon.svg). */
export function AppMark({ size = 32, className }: { size?: number; className?: string }) {
  const gid = `hx-mark-${useId().replace(/:/g, "")}`;
  return (
    <svg viewBox="0 0 64 64" width={size} height={size} className={cx("shrink-0", className)} aria-hidden="true">
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#5b4ff0" />
          <stop offset="1" stopColor="#9a4ff0" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="14" fill={`url(#${gid})`} />
      <g fill="#fff">
        <path d="M14 50 V38 q0-2 2-3 l5-3 V50 q0 2-2 2 h-3 q-2 0-2-2z" />
        <path d="M27 50 V32 q0-2 2-3 l5-3 V50 q0 2-2 2 h-3 q-2 0-2-2z" />
        <path d="M40 50 V26 q0-2 2-3 l5-3 V50 q0 2-2 2 h-3 q-2 0-2-2z" />
      </g>
      <path d="M12 31 C22 31 26 18 36 16 C42 15 46 14 50 11" fill="none" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" />
      <path d="M43 9.5 L51.5 10 L48.5 18" fill="none" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

type Kind = "lockup" | "mark" | "wordmark";
type Tone = "white" | "black" | "auto";

/**
 * Harvionyx company logo. Files come from `npm run brand` (scripts/prepare_brand.py) and live in
 * public/brand/. If a file is missing, a text wordmark is shown so the layout never breaks.
 */
export function CompanyLogo({ kind = "lockup", tone = "auto", className }: { kind?: Kind; tone?: Tone; className?: string }) {
  const [missing, setMissing] = useState(false);
  const ref = useRef<HTMLImageElement>(null);
  const src = (t: "white" | "black") => `/brand/harvionyx-${kind}-${t}.png`;

  // A static page can fail to load the image before React attaches onError; catch that case too.
  useEffect(() => {
    const img = ref.current;
    if (img && img.complete && img.naturalWidth === 0) setMissing(true);
  }, []);

  if (missing) {
    if (kind === "mark") return null; // the wordmark next to it already names the company
    return (
      <span className={cx("inline-flex items-center font-bold uppercase leading-none tracking-[0.22em]",
        tone === "white" ? "text-white" : tone === "black" ? "text-black" : "text-ink", className)}
        style={{ fontSize: "0.9em" }}>
        Harvionyx
      </span>
    );
  }
  const img = (
    // eslint-disable-next-line @next/next/no-img-element -- static export, plain img is correct here
    <img ref={ref} src={src(tone === "white" ? "white" : "black")} alt="Harvionyx" className={cx("block w-auto", className)}
      onError={() => setMissing(true)} draggable={false} />
  );
  if (tone !== "auto") return img;
  return (
    <picture>
      <source srcSet={src("white")} media="(prefers-color-scheme: dark)" />
      {img}
    </picture>
  );
}
