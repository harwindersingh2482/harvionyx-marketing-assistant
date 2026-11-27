# Harvionyx Marketing Assistant

An AI marketing assistant for one brand (or several workspaces). It watches **news, YouTube and Instagram** plus **world trends**, finds and tracks **competitors** on its own, and turns all of it into a ranked list of post ideas. For each idea you pick, it writes ready-to-paste briefs for **LinkedIn, Instagram and YouTube**: post copy, image and carousel prompts, and a shot-by-shot video brief.

You publish the posts yourself, then paste the post URL back in. The assistant collects the results and learns what works for you. When a new idea resembles something you posted before, it warns or boosts it based on how that post did.

Everything runs **free by default**. Every API key is optional, and the app works with no keys at all.

## Using the app (Windows)

You only need one file: **`Harvionyx Marketing Assistant.exe`**.

1. **Double-click it.** If Windows shows "Windows protected your PC", click **More info**, then **Run anyway** (this appears because the file is new to Windows, not because something is wrong).
2. **It installs itself.** The first time, it copies itself to your programs folder and adds **Harvionyx Marketing Assistant** to the Start menu and the desktop. From then on, open it from either shortcut. You can delete the file you downloaded.
3. **The app opens in its own window**, like any other program (no browser needed; it uses Microsoft Edge WebView2, which comes with Windows 10 and 11). The first time, create your owner account (email and password). Then fill in your niche and keywords in **Settings**, and add any API keys you have under **Settings → API keys** (all optional).
4. **It lives next to the clock.** Closing the window does not stop the app, so scheduled idea searches keep running. A Harvionyx icon stays in the system tray (click the **^** arrow next to the clock if you don't see it). Click the icon, or open the shortcut again, to bring the window back. Right-click it for:
   - **Get password reset code** if you forgot your password (see below)
   - **Open data folder** and **Open log file**
   - **Start with Windows**, to have it start when you sign in
   - **Quit**, to stop the app completely.

**Your data** (posts, ideas, settings, saved API keys, backups, logs) is kept in `%LOCALAPPDATA%\Harvionyx Marketing Assistant` (paste that into the File Explorer address bar to open it). It is separate from the program, so updating or reinstalling never touches it. To back up, copy that folder while the app is not running.

**Updating:** double-click the new `.exe` you were given. If the old version is running, it asks to close it first, then installs the new one and opens it. Your data stays.

**Forgot your password?** Right-click the tray icon and click **Get password reset code**. A box shows a short code. On the login page click **Forgot password?** and enter the code with your new password. Each code works once, for 30 minutes. Only someone using this PC can get a code.

**Something went wrong?** If the app cannot start, a message tells you where the details were saved (`logs\harvionyx.log` in the data folder). Send that file to whoever set the app up for you. API keys are never written to it.

**Uninstalling:** right-click the tray icon and click **Quit**. Turn off **Start with Windows** first if you switched it on. Then delete the two shortcuts (Start menu and desktop) and the folder `%LOCALAPPDATA%\Programs\Harvionyx Marketing Assistant`. Your data folder stays until you delete `%LOCALAPPDATA%\Harvionyx Marketing Assistant` too.

Everything below this line is for developers.

```
Sources ──► Ideas ──► Score & rank ──► Top 10 ──► Briefs ──► Pending actions ──► You post ──► Paste URL
 news         (dedupe,   (fit, freshness,              (copy, prompts,                              │
 YouTube       expire)    momentum, past                video brief)                                ▼
 Instagram                performance…)                                      Metrics ◄── API / manual / CSV
 world trends × niche ◄──────────────────── Learnings ◄── Outcomes (vs your own baseline) ◄──┘
 competitors' breakouts                     Content → commerce funnel (UTM links + website snippet)
```

## What it does

| Area | What you get |
|---|---|
| **Idea funnel** | Ideas come from niche news (Google News plus your RSS feeds), YouTube trending and search, competitor breakout posts, and **world trends fused with your niche** (for example, a big game launch becomes "launch lessons for SaaS marketers"). Near-duplicates are merged and stale ideas expire. You can also add ideas by hand. |
| **Scoring** | Each idea is scored on niche fit, freshness, momentum, competitor proof, platform fit, effort and **past performance**. Scores come from an LLM when a key is set, otherwise from heuristics. You can tune the weights in Settings. |
| **Competitors** | Competitors are discovered automatically from your niche, keywords and website, and you can add your own. Follower growth and **breakout posts** (2× a competitor's own median) are tracked daily. Sources: YouTube channels, and Instagram Business/Creator accounts. |
| **Briefs** | For LinkedIn (text post, carousel), Instagram (carousel, reel) and YouTube (Short, long video): hook, body, CTA, hashtags, image and carousel prompts, video brief, and a tracking link. **No images or videos are generated**, only prompts. |
| **Pending actions** | One queue of everything waiting to be posted. Mark a brief as published by pasting its URL; the URL is checked against the platform. |
| **Analytics** | Views, engagement and clicks per platform, a weekly trend, and best and worst posts. Metrics come from APIs when keys are set, by hand, or by CSV import (for example, a LinkedIn export). |
| **Learning loop** | Each post is labelled win, average or flop against **your own** baseline. These outcomes become learnings ("carousels on LinkedIn do 1.8× better"), and the learnings feed back into scoring and new ideas. |
| **Content to commerce** | UTM tracking links plus a small website snippet record visits, sign-ups and purchases, so each post shows clicks, leads and revenue. |
| **Audience** | Worldwide by default (`GLOBAL`), always in English. You can narrow it to specific countries. |
| **Plans** | Plans and feature flags are built in. Everything is in the free plan now; paid plans later only need new plan rows plus billing. |

**Honest limits**
- LinkedIn has no competitor API, so it is a publish target only. LinkedIn post stats need Community Management API approval. Until you have it, type the numbers in or import a CSV.
- Instagram competitor data covers only Business and Creator accounts (Meta Business Discovery).
- The learning loop needs a few weeks of published posts before its advice means much.

## Stack

| Part | Tech |
|---|---|
| Backend | Python 3.11, FastAPI, SQLAlchemy 2, **SQLite**, APScheduler, httpx, JWT auth (scrypt hashes) |
| AI | Router across Groq → Gemini → OpenAI → Anthropic (first configured one wins, retries, fallback), with heuristics when none is set |
| Frontend | Next.js 16 static export, React 19, TanStack Query, Tailwind 4, Recharts, hosted on **Cloudflare Pages** |
| Tests | pytest + respx (coverage kept at 85%+), Vitest + Testing Library, Playwright end-to-end |

## Quick start (local, no keys needed)

Backend:

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
DEMO_MODE=true uvicorn app.main:app --reload   # PowerShell: $env:DEMO_MODE="true"; uvicorn app.main:app --reload
```

Frontend (in a second terminal):

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. The first visit asks you to create the owner account, then fill in your niche and keywords in Settings. `DEMO_MODE=true` uses sample data, so every page works without keys. Leave it off to use real sources.

## API keys

Enter them in the app under **Settings → API keys** (owner only; saved on the machine running the backend), or copy [`.env.example`](.env.example) to `.env` in the repo root. Fill in only what you have; every key is optional. A real environment variable wins over a key saved in the app. On a shared server you can turn the screen off with `KEYS_EDITABLE=false`.

| Key | What it unlocks | Cost |
|---|---|---|
| `GROQ_API_KEY` or `GEMINI_API_KEY` | AI scoring, summaries and briefs (one is enough) | free tier |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | Extra fallback providers | paid |
| `YOUTUBE_API_KEY` | Trending and search ideas, competitor channels, your video metrics | free (10k units/day) |
| `META_ACCESS_TOKEN` + `INSTAGRAM_BUSINESS_ACCOUNT_ID` | Your Instagram metrics, competitor Business/Creator accounts | free |
| `LINKEDIN_ACCESS_TOKEN` + `LINKEDIN_ORG_ID` | LinkedIn company-page post stats (needs API approval) | free |
| `TAVILY_API_KEY` or `SERPER_API_KEY` | Web search for automatic competitor discovery | free tier |

News (Google News + RSS), world trends (Google Trends RSS per country + Wikipedia most-read) and the tracking snippet need no key. Set `BOT_CONTACT_URL` to your website so Wikipedia and the feeds can see who is calling (their etiquette asks for it).

## Background jobs

They run inside the backend; each one can also be started from **Settings → Jobs**.

| Job | Every |
|---|---|
| World trends + trend fusion | 3 h |
| Niche news | 6 h |
| Post metrics | 12 h |
| Competitor monitoring, outcomes + learnings | 24 h |
| Competitor discovery, ideas from learnings | 7 days |

## Deploy

Frontend on Cloudflare Pages, backend with SQLite on an always-on machine (your PC or a small VPS) behind Cloudflare Tunnel. Step by step: **[docs/deploy.md](docs/deploy.md)**.

## Desktop app (Windows EXE): building it

One windowed file that runs the UI and the API together, with a tray icon (`backend/desktop.py`, `backend/app/tray.py`, `backend/harvionyx.spec`). Needs Node 22+ and `backend\.venv`. In PowerShell, from the repo root:

```powershell
.\scripts\build_exe.ps1
```

The script checks the tools, reinstalls UI packages when `package-lock.json` changed, builds the UI for same-origin use, installs the pinned packages from `backend/requirements-build.txt`, packages the EXE, **smoke-tests it** (temporary data folder, port 8797, waits for `/health`), and copies it to **`release\Harvionyx Marketing Assistant.exe`**. That is the file to hand over. Quit the app from the tray before rebuilding.

- **Version:** `backend/app/version.py` is the single source. It is shown in the EXE's file properties, the tray tooltip, the API docs and the log. Bump it for every build you hand over.
- **Icon:** `frontend/public/harvionyx.ico`, drawn from the app mark by `backend\.venv\Scripts\python scripts\make_icon.py`. `frontend/scripts/prepare_brand.py` replaces it with the company logo.
- **Address:** http://127.0.0.1:8765, or 8766-8770 if another program holds 8765. The port is saved in `port.txt` in the data folder, so the address (and the login the window remembers for it) stays the same.
- **App window:** `backend/app/window.py` shows the UI in a native window with pywebview on Edge WebView2. Its cookies and saved login live in `webview\` in the data folder. Closing the window hides it while the tray icon exists. If WebView2 is missing, the app opens in the browser instead.
- **One copy only:** a named Windows lock; a second double-click brings the open window to the front (through a token-protected `/__harvionyx/show` call).
- **Self-install:** the EXE copies itself to `%LOCALAPPDATA%\Programs\Harvionyx Marketing Assistant`, adds shortcuts and starts the installed copy. If anything fails it simply runs where it is.
- **Data** (database, `.env`, secret key, `port.txt`, `logs\harvionyx.log`, `backups\`) lives in `%LOCALAPPDATA%\Harvionyx Marketing Assistant`. The packaged EXE reads only the `.env` in that folder. The database is upgraded automatically when a new version adds columns (a backup is saved first; see `backend/app/db.py`).
- **Logs** rotate at 1 MB (3 old files kept). API keys and tokens in URLs are masked.
- **Switches** (environment variables): `HARVIONYX_HOME=<folder>` (other data folder), `HARVIONYX_NO_INSTALL=1` (no self-install; use it for tests), `HARVIONYX_NO_BROWSER=1` (no window or browser; headless), `HARVIONYX_NO_WINDOW=1` (browser instead of the app window), `HARVIONYX_NO_TRAY=1`, `PORT=<n>`. `"Harvionyx Marketing Assistant.exe" --reset-code` shows a password reset code without the tray.
- The secret key is created on first run and reused. You don't need to set `SECRET_KEY`.
- To test without building: `cd frontend; $env:NEXT_PUBLIC_API_URL='/'; npx next build`, then `$env:HARVIONYX_HOME="$env:TEMP\hx-test"; backend\.venv\Scripts\python backend\desktop.py`.

### Host names (ALLOWED_HOSTS)

The desktop app only answers requests addressed to `127.0.0.1`, `localhost` or `[::1]` (any port). This blocks "DNS rebinding", where a web page tries to reach the app on your PC under its own name. On a server or behind Cloudflare Tunnel, set `ALLOWED_HOSTS` to your public host names, comma-separated, for example `ALLOWED_HOSTS=api.yourdomain.com` (`*.yourdomain.com` works; `*` turns the check off). The host in `PUBLIC_API_URL` is allowed automatically, so the website tracking snippet (`/t/...`) keeps working. With `ALLOWED_HOSTS` blank and no built UI, a server deployment does not check the host.

## Logo files

The company logo is read from `frontend/public/brand/`. Save your Harvionyx logo (either the black-on-white or white-on-black square) and run:

```bash
python frontend/scripts/prepare_brand.py path/to/harvionyx-logo.png
```

It writes the full logo, the H mark and the wordmark (white and black, transparent) plus `frontend/public/harvionyx.ico`, which the EXE build uses as its icon. Until then the app shows a text wordmark. The Marketing Assistant's own mark is `frontend/app/icon.svg`.

## Tests

```bash
cd backend && pytest --cov=app && ruff check . && bandit -q -r app desktop.py -c pyproject.toml
cd frontend && npm run typecheck && npm test && npm run build
cd frontend && npx playwright install chromium && npm run e2e   # full journey against the real backend in demo mode
```

CI runs all of these on every push and pull request ([.github/workflows/ci.yml](.github/workflows/ci.yml)). On `main` (or when started by hand) it also builds and smoke-tests the Windows EXE and keeps it as a download.

Python packages are pinned to exact versions in `backend/requirements*.txt`. To upgrade one, change its version, reinstall, run the tests, then rebuild.

## Project layout

```
backend/
  app/api/          REST endpoints (auth, profile, ideas, briefs, actions, competitors, trends, insights, jobs)
  app/services/     discovery, scoring, briefs, competitors, learning, funnel, plans
  app/connectors/   news, YouTube, Instagram, LinkedIn, web search, trends (+ demo data)
  app/llm/          provider router, prompts, heuristic fallbacks
  app/jobs/         scheduler and job runner
  tests/
frontend/
  app/              pages (dashboard, top, actions, ideas, trends, competitors, analytics, learnings, commerce, settings)
  components/ lib/  UI kit, API client, hooks
  tests/ e2e/       unit tests, Playwright journey
docs/               deploy guide, OpenAPI spec
```

The API docs are served live at `/docs` on the backend; a snapshot is in [docs/openapi.json](docs/openapi.json).
