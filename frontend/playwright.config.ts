import { defineConfig, devices } from "@playwright/test";
import { tmpdir } from "node:os";
import { join } from "node:path";

// E2E runs the real FastAPI backend in DEMO_MODE (no API keys, sample data) against the
// real static export, so it tests exactly what gets deployed to Cloudflare Pages.
const API_PORT = 8100;
const WEB_PORT = 3100;
const python = process.env.PYTHON ?? (process.platform === "win32" ? ".venv\\Scripts\\python.exe" : ".venv/bin/python");
const home = join(tmpdir(), `harvionyx-e2e-${Date.now()}`);
const db = join(home, "e2e.db").replace(/\\/g, "/");

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `${python} -m uvicorn app.main:app --host 127.0.0.1 --port ${API_PORT}`,
      cwd: "../backend",
      url: `http://127.0.0.1:${API_PORT}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        HARVIONYX_HOME: home, // keys saved in Settings go here, not into backend/data
        DEMO_MODE: "true",
        DATABASE_URL: `sqlite:///${db}`,
        SCHEDULER_ENABLED: "false",
        APP_ENV: "test",
        SECRET_KEY: "e2e-only-secret-key-not-for-production-0123456789",
        FRONTEND_ORIGINS: `http://127.0.0.1:${WEB_PORT}`,
        PUBLIC_API_URL: `http://127.0.0.1:${API_PORT}`,
      },
    },
    {
      command: `npx next build && node e2e/serve.mjs out ${WEB_PORT}`,
      url: `http://127.0.0.1:${WEB_PORT}/login/`,
      reuseExistingServer: false,
      timeout: 240_000,
      env: { NEXT_PUBLIC_API_URL: `http://127.0.0.1:${API_PORT}` },
    },
  ],
});
