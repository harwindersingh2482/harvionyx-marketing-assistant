# Handoff prompt: Harvionyx Marketing Assistant

Paste everything below the line into any AI coding agent and give it access to this project folder
(`harvionyx-marketing-assistant`).

---

You are continuing work on an existing, working project called **Harvionyx Marketing Assistant**.
The project folder you have is the whole codebase. Read `README.md` first, then this brief. Do not rebuild
or restructure anything; the app is complete and tested. Your job is to continue from where it stopped.

## 1. What the product is

A self-hosted marketing assistant for the owner's company, Harvionyx. It researches what to post, writes
content briefs, tracks what was published and learns what works. It is a rebuild of the owner's earlier
repo `moveup-content-ops-bot` (that repo's git history is still in this folder; the new code replaced it).

Rules the owner set, all already implemented. Keep them:

- **Free now, upgradeable later.** Plans and feature flags exist (`backend/app/services/plans.py`); the
  free plan is the default. No paid service is required to run.
- **Sources: only news, YouTube, LinkedIn and Instagram.** No TikTok, Reddit, X or others.
- **Competitors:** the AI discovers and monitors competitors automatically (web search plus YouTube and
  Instagram, including big players and their growth). The owner can also add them by hand.
- **LinkedIn is a publish target only.** No competitor research on LinkedIn; LinkedIn post ideas come from
  trends on the other platforms.
- **World trends** (for example a big game launch) are detected and fused with the owner's niche. Politics,
  tragedies and unsafe topics are filtered out (`backend/app/services/trends.py`).
- **Content generation produces text only:** post text, image prompts, carousel prompts and video briefs.
  No image or video generation.
- **Workflow:** ideas → scored Top 10 → briefs → **Pending actions** queue → the owner publishes **manually**
  and pastes the post URL → metrics are collected → learnings.
- **Analytics dashboard and a learning loop.** When a new idea resembles a past one, its past performance is
  shown and affects the score.
- **Content-to-Commerce funnel**, with a website tracking snippet (`/t/event`).
- **Audience is worldwide, in English.** The default market is GLOBAL; specific countries are optional.
- **Hosting:** either the Windows desktop EXE (the owner's main choice now) or Cloudflare Pages for the
  frontend plus a SQLite backend behind Cloudflare Tunnel (`docs/deploy.md`).

## 2. Owner's working rules (important)

- **API keys and credentials never go in code.** The owner adds them later, either in the app
  (Settings → API keys) or in `.env`. Never write real keys anywhere, never ask the owner to paste them into
  chat, and use only obvious fake values in tests.
- **Do not commit or push until the owner asks.** All current work is uncommitted (about 38 changed paths).
  The git remote points at the old repo, so pushing would overwrite the owner's old project. Ask first.
- **Don't skip tests.** Every change must be tested, and the full suites rerun before you say it's done.
- The owner writes informally, often by voice dictation. Work out the intent, and confirm only real
  decisions. Explain things in plain language.
- The owner's latest goal: **"install the EXE, put my API keys into the app, and use it. Data stays on my
  PC. No deploying."** That is done; see section 4.

## 3. Tech stack and layout

**Backend** (`backend/`)
- Python 3.11, FastAPI, Pydantic v2 with pydantic-settings, SQLAlchemy 2 on SQLite (`create_all`, WAL
  mode), APScheduler 3, httpx and feedparser.
- PyJWT auth with scrypt password hashes. The first registered user becomes the workspace owner.
- `app/config.py`: all settings. `data_dir()` picks where the database and saved keys live:
  `HARVIONYX_HOME` if set, else `%LOCALAPPDATA%\Harvionyx Marketing Assistant` when frozen (EXE), else
  `backend/data`.
- `app/main.py`: app factory. It refuses a weak `SECRET_KEY` when `APP_ENV=production`. It serves the built
  UI from `WEB_DIR` at `/`, mounted after the API routes.
- `app/api/`: `auth.py`, `research.py`, `content.py` and `insights.py`. `insights.py` covers analytics,
  learnings, commerce, jobs, system status, `/api/system/keys` and `/health`, which returns
  `{"status":"ok","app":"harvionyx"}`.
- `app/connectors/`:
  - Public feeds: Google News, Google Trends RSS and Wikipedia most-read. Wikipedia needs a contact URL in
    the User-Agent; see `base.user_agent()` and `BOT_CONTACT_URL`.
  - YouTube, plus `social.py` for Instagram and LinkedIn.
  - Web search (Tavily or Serper), web fetching, and demo connectors used when `DEMO_MODE=true`.
- `app/llm/`: router with fallback order groq → gemini → openai → anthropic. With no key it uses built-in
  templates.
- `app/services/`: scoring, trends, news, competitors, briefs, analytics, learning, commerce, embeddings
  (hashing by default), plans, and `keys.py` (see section 4).
- `app/jobs/scheduler.py`: background jobs. Trends every 3 h, news 6 h, metrics 12 h, competitors and
  learnings 24 h, discovery 7 days.
- `desktop.py`: EXE launcher.
  - Picks port 8765, or reuses a running copy.
  - Creates and persists a secret key in the data folder (`secret.key`).
  - Copies `.env.example` there, sets `WEB_DIR`, runs uvicorn and opens the app in its own window
    (`app/window.py`, pywebview on Edge WebView2; the window owns the main thread and the tray runs
    beside it). Closing the window hides it; Quit in the tray ends the app. No WebView2 → browser.
  - `HARVIONYX_NO_BROWSER=1` opens no window or browser (useful for testing); `HARVIONYX_NO_WINDOW=1`
    uses the browser instead of the app window.
- `harvionyx.spec`: PyInstaller spec (one file, no console window; tray icon). It bundles `frontend/out` as `web`, plus
  `.env.example`. It uses `frontend/public/harvionyx.ico` as the icon if that file exists.
- `Dockerfile` (data in `/data` via `HARVIONYX_HOME`) and `../docker-compose.yml` (optional `tunnel` profile
  for Cloudflare).
- Tests live in `tests/`, 314 in total. `conftest.py` gives every test an isolated temporary DB, demo
  connectors and a fake LLM.

**Frontend** (`frontend/`)
- Next.js 16 static export (`output: "export"`, `trailingSlash`), React 19, TanStack Query, Tailwind 4
  and Recharts.
- Pages: dashboard, `top`, `actions` (Pending actions), `ideas`, `trends`, `competitors`, `analytics`,
  `learnings`, `commerce`, `settings` and `login`.
- `lib/api.ts`: `API_URL = NEXT_PUBLIC_API_URL ?? "http://localhost:8000"`. The EXE build uses
  `NEXT_PUBLIC_API_URL=/`, which means "same origin".
- `components/Brand.tsx`:
  - `AppMark`: the app's own logo, an indigo tile with rising bars and an arrow (same as `app/icon.svg`).
  - `CompanyLogo`: the Harvionyx logo from `public/brand/*.png`. If those files are missing it falls back
    to a text "HARVIONYX".
- `scripts/prepare_brand.py`: turns the owner's logo image into the brand PNGs and `public/harvionyx.ico`.
  Needs Pillow, which is in the backend dev requirements.
- Tests:
  - Vitest unit tests in `tests/` (44).
  - Playwright end-to-end test in `e2e/journey.spec.ts`. It runs the real backend in demo mode with a
    temporary `HARVIONYX_HOME` and covers the full journey, including saving a key in Settings.

**Other files**
- `.github/workflows/ci.yml`:
  - Backend: ruff, bandit, pytest with coverage ≥85% (currently 93%), pip-audit.
  - Frontend: npm audit, typecheck, tests, build.
  - End-to-end test.
- `scripts/build_exe.ps1`: builds the UI (with `NEXT_PUBLIC_API_URL=/`), installs PyInstaller into
  `backend/.venv`, then packages.
  - It deliberately uses `$ErrorActionPreference="Continue"`. With "Stop", Windows PowerShell 5.1 treats
    PyInstaller's stderr progress as a failure. Each step checks `$LASTEXITCODE` instead.
- `.env.example` documents every setting. `DATABASE_URL` and `HARVIONYX_HOME` are deliberately left as
  comments so the defaults (and Docker's `/data`) apply.

## 4. What was done most recently (all tested)

0. **Own app window (2026-11-27).** The EXE no longer opens a browser tab: it shows the app in a normal
   Windows window (`backend/app/window.py`, pywebview 6.2.1 on Edge WebView2). Closing the window keeps the
   app running in the tray; the tray icon or a second double-click brings it back; Quit ends it. If
   WebView2 is missing, it falls back to the browser. Tests: `backend/tests/test_window.py`.
1. **Full review and fix pass (2026-11-27).** A multi-agent review over 7 areas found 92 confirmed
   problems; all were fixed and each fix has tests. Highlights:
   - Desktop: windowed EXE with a tray icon (`app/tray.py`), one copy only (named Windows lock), self-install
     to `%LOCALAPPDATA%\Programs\Harvionyx Marketing Assistant` with Start-menu and desktop shortcuts,
     the port kept in `port.txt`, rotating log `logs\harvionyx.log` with keys masked (`app/logsetup.py`),
     version in `app/version.py` (1.0.0).
   - Password recovery: one-time reset code from the tray (or `--reset-code`), `POST /api/auth/reset`
     and `/api/auth/change-password`, rate-limited (`app/services/recovery.py`, `PasswordCard.tsx`).
   - Safety: Host-header check against DNS rebinding (`ALLOWED_HOSTS`), safe database upgrades with a
     backup first (`db.py`).
   - Reliability: jobs commit before every slow AI call, so the app never waits on the SQLite write lock;
     a locked database gives a plain "busy, try again" (503) instead of a crash; one broken competitor no
     longer stops the others; a non-feed RSS address gives a clear error; times from the browser are
     converted to UTC properly.
   - Content: long headlines in template posts are cut at a natural break and never mid-name.
   - Plain-English error messages throughout the UI.
   - `scripts/build_exe.ps1` checks tools, builds, smoke-tests and copies the EXE to
     `release\Harvionyx Marketing Assistant.exe` (`release/` is git-ignored).
   - Tried as a user from the built EXE with a temporary data folder: sign-up, settings, "Find new ideas
     now" (40 real ideas in ~20 s with no keys), writing 3 posts, a second launch handing off, and the
     reset code (wrong code refused, right code works once). The tray menu itself was not clicked through
     (tests used `HARVIONYX_NO_TRAY=1`).

1. **Desktop mode / EXE.**
   - The database and keys live in `%LOCALAPPDATA%\Harvionyx Marketing Assistant`, which survives updates.
   - The UI and API run in one process on one address.
   - The secret key is generated automatically.
   - Opening the EXE a second time brings the app window to the front.
   - The EXE to hand over is `release\Harvionyx Marketing Assistant.exe` (about 40 MB). Smoke-tested for
     real: pages load, register and login work, a key saved in the app showed YouTube as "connected"
     immediately, and data, keys and login survived a restart.
2. **API keys screen** (Settings → API keys).
   - Backend: `backend/app/services/keys.py` plus `GET` and `PUT /api/system/keys`. They are owner-only,
     and `KEYS_EDITABLE=false` turns them off.
   - Keys are written to `<data folder>/.env`. Other lines in that file are kept, and a blank value removes
     a key.
   - Values with spaces, quotes, `#`, backslashes or newlines are rejected, as are unknown names. This
     blocks injecting other settings.
   - After saving, the settings cache is cleared so keys apply at once.
   - Secrets come back masked (`••••` plus the last 4 characters). A real environment variable wins over
     the file and shows as "set by system".
   - Tests: `backend/tests/test_keys.py` and `backend/tests/test_desktop.py`.
3. **Fixes from the live review.**
   - Wikipedia returned 403: fixed with a contact URL in the User-Agent.
   - Political and tragic headlines were being fused with the niche: fixed with word lists and avoid-list
     categories.
   - Template fusion (used when there is no LLM key) now fuses only short named topics, never long news
     headlines.
4. **Branding.** The app logo was created, and the company logo slots are wired into the sidebar and the
   login page.

Last verified results (2026-11-27, after the fix pass):
- Backend: 314 passed, coverage 93%, ruff clean, bandit 0 issues.
- Frontend: typecheck clean, 44 unit tests pass, Playwright end-to-end test passes.
- EXE: built (40 MB) and smoke-tested by `build_exe.ps1`.

## 5. What is left / next steps

1. **Company logo files (needs the owner).** The owner pasted two Harvionyx logos into chat, but they were
   never saved to disk. Both versions are an "H" mark above the HARVIONYX wordmark: black on white, and
   white on black.
   - Ask the owner to save one, for example as `frontend/brand-source.png`.
   - Then run `backend\.venv\Scripts\python frontend/scripts/prepare_brand.py frontend/brand-source.png`.
   - Check that `frontend/public/brand/*.png` and `frontend/public/harvionyx.ico` look right (open the
     images).
   - Rebuild the EXE with `.\scripts\build_exe.ps1` so it gets the icon.
   - Until then a text wordmark shows.
2. ~~Live check of the trend-fusion fix~~ **Done 2026-11-27.** Ran against real feeds with no AI key:
   Wikipedia loads (no 403), and only harmless topics were fused. The run also showed gaps in the word
   filter (party names, crime/sentencing, storms/explosions, courtroom, adult terms). Those were added to
   `trends.py` and covered by `test_rule_safety_live_gaps` with the real headlines. "theft" is
   deliberately not a word, because it blocked "Grand Theft Auto VI". Known limit: politicians named
   without a keyword (for example "winston peters") get through the word filter. The LLM safety pass
   catches those once an AI key is set. The bandit B105 false positives in `keys.py` were fixed with a
   `_field()` helper, and the EXE was rebuilt and smoke-tested.
3. **GitHub:** pushed 2026-11-27 to the private repo `harvionyx-marketing-assistant` (remote `origin`, branch `main`). The old repo is kept as remote `old-origin`; never push to it.
4. Optional ideas to offer, not do unasked:
   - A "Test connection" button per key.
   - Code signing, so Windows SmartScreen doesn't warn about the unsigned EXE.

## 6. How to run and test (Windows, from the project folder)

Backend setup, once:
```
python -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.txt -r backend\requirements-dev.txt
```

Backend checks, run inside `backend`:
```
.venv\Scripts\python -m pytest -q --cov=app --cov-fail-under=85
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m bandit -q -r app desktop.py -c pyproject.toml
```

Frontend, run inside `frontend` (`npm ci` once first):
```
npx tsc --noEmit
npx vitest run
npm run e2e
```

Development servers, two terminals:
- Backend: `backend\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --port 8000`
- Frontend: `npm --prefix frontend run dev`, then open http://localhost:3000

Desktop EXE:
- Build: `.\scripts\build_exe.ps1`, which writes `backend\dist\Harvionyx Marketing Assistant.exe`.
- To test without touching real data, set `HARVIONYX_HOME` to a temporary folder, `HARVIONYX_NO_BROWSER=1`
  and `PORT=8799`, then hit `/health`.

## 7. Gotchas learned the hard way

- `ls` in Git Bash hides dotfiles. Use `ls -a` to see `.env` and `.env.example`.
- When editing Python files through shell heredocs, `\b` in regexes became a backspace character once.
  Prefer a proper file-edit tool for regex code.
- Next.js inlines `NEXT_PUBLIC_*` at build time, and `$env:X = ""` in PowerShell deletes the variable. That
  is why the EXE build uses `/` (meaning same origin) instead of an empty string.
- In Playwright, use `getByLabel(..., { exact: true })`. Exclude Next's route announcer when looking for
  `role=alert`.
- A `.env` loaded by docker compose overrides the Dockerfile's `ENV`. Never put blank `HARVIONYX_HOME=` or
  relative `DATABASE_URL=` lines in an `.env` used with Docker.
