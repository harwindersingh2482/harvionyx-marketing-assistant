# Deploying Harvionyx (free)

```
Browser ──► Cloudflare Pages (static frontend, free)
   │
   └──► https://api.yourdomain.com ──► Cloudflare Tunnel ──► backend + SQLite on your PC or a VPS
```

The frontend is plain static files, so Cloudflare Pages hosts it for free. The backend keeps its data in a SQLite file and runs background jobs, so it needs an **always-on machine with a persistent disk**:

- **Your own PC or a mini PC:** free, and it works as long as the machine stays on.
- **A small VPS** (Oracle Cloud Always Free, Hetzner, DigitalOcean): best if your PC isn't always on.

Don't use free "serverless" hosts (Render free, Vercel, Railway trial) for the backend. They sleep and wipe the disk, which deletes the SQLite database and stops the scheduled jobs.

You need a domain on Cloudflare for the `api.` hostname. If you don't have one, use a quick tunnel for testing (step 2b).

---

## 1. Backend

### Option A: Docker (recommended)

```bash
cp .env.example .env
```

Then edit `.env` and set at least:

- `APP_ENV=production`
- `SECRET_KEY`: generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`
- `FRONTEND_ORIGINS=https://<your-project>.pages.dev` (add your custom domain too, if you use one)
- `PUBLIC_API_URL=https://api.yourdomain.com`
- any API keys you have

```bash
docker compose up -d --build
```

```bash
curl http://localhost:8000/health
```

The data lives in the Docker volume `harvionyx-data`. Back it up with:

```bash
docker compose cp api:/data/harvionyx.db ./backup-$(date +%F).db
```

### Option B: plain Python (no Docker)

```bash
cd backend
python -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
```

```bash
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Keep it running with systemd (Linux), NSSM or Task Scheduler (Windows), or `pm2`. Always run **one** process (no `--workers`), because SQLite and the built-in scheduler expect a single process. The database file is `backend/data/harvionyx.db`. Copy it somewhere safe regularly.

## 2. Public HTTPS URL with Cloudflare Tunnel

No open ports, no static IP, and HTTPS is included.

**a) Named tunnel (permanent URL)**

1. Go to Cloudflare dashboard → **Zero Trust → Networks → Tunnels → Create a tunnel** and choose the *Cloudflared* type.
2. Copy the tunnel token into `.env` as `CLOUDFLARE_TUNNEL_TOKEN=...`.
3. Under **Public hostname**, add `api.yourdomain.com`. For the service, use:
   - `http://api:8000` if you use Docker Compose;
   - `http://localhost:8000` if cloudflared runs directly on the machine.
4. Start the tunnel:

   ```bash
   docker compose --profile tunnel up -d
   ```

   Or, if you installed cloudflared yourself:

   ```bash
   cloudflared tunnel run --token <token>
   ```

5. Check `https://api.yourdomain.com/health`.

**b) Quick tunnel (testing only; the URL changes every restart)**

```bash
cloudflared tunnel --url http://localhost:8000
```

## 3. Frontend on Cloudflare Pages

1. Push the repo to GitHub.
2. Cloudflare dashboard → **Workers & Pages → Create → Pages → Connect to Git**, then pick the repo.
3. Build settings:

   | Setting | Value |
   |---|---|
   | Framework preset | None |
   | Root directory | `frontend` |
   | Build command | `npm ci && npm run build` |
   | Build output directory | `out` |
   | Environment variable | `NEXT_PUBLIC_API_URL` = `https://api.yourdomain.com` |
   | Environment variable | `NODE_VERSION` = `22` |

4. Deploy. Security headers come from `frontend/public/_headers`.
5. Make sure the Pages URL (and any custom domain) is in the backend's `FRONTEND_ORIGINS`, then restart the backend.

`NEXT_PUBLIC_API_URL` is baked in at build time. If the API address changes, redeploy Pages.

## 4. First run

1. Open the Pages URL and create the **owner account**. This first sign-up is always allowed. Later sign-ups are blocked unless `ALLOW_SIGNUP=true`.
2. In **Settings**, fill in your niche, keywords, website and platforms, and choose `GLOBAL` or specific country codes.
3. On the **Dashboard**, click **Find new ideas now**. Under **Competitors**, click **Find competitors**.
4. To track website conversions, paste the snippet from **Commerce** into your site's `<head>`.

## Security checklist

- [ ] `APP_ENV=production` and a random `SECRET_KEY` of 32+ characters. The backend refuses to start otherwise.
- [ ] `ALLOW_SIGNUP=false` unless you really want public sign-ups.
- [ ] `FRONTEND_ORIGINS` lists only your own frontend URLs.
- [ ] `.env` is never committed (it's in `.gitignore`).
- [ ] The backend port is bound to `127.0.0.1` and reached only through the tunnel. The compose file already does this.
- [ ] Regular copies of the SQLite file.

## Upgrading later

- **More traffic or a team:** switch `DATABASE_URL` to Postgres (`postgresql+psycopg://...`, and `pip install psycopg[binary]`). The models are plain SQLAlchemy. Add Alembic migrations before changing the schema on a live database. Today the schema is created on startup with `create_all`, which adds new tables but doesn't change existing ones.
- **Paid plans:** add rows to `DEFAULT_PLANS` in `backend/app/services/plans.py` with their `limits` and `features`. Then connect a billing webhook (Stripe or Razorpay) that sets `workspace.plan_code`.
