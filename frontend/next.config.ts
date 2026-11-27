import type { NextConfig } from "next";

// Static export: the whole UI is plain files served by Cloudflare Pages.
// The browser talks to the FastAPI backend at NEXT_PUBLIC_API_URL.
const config: NextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  reactStrictMode: true,
};

export default config;
