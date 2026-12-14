# Deployment

Three parts: **PostgreSQL**, the **backend** (API + worker, Docker) and the **frontend** (GitHub Pages).
The frontend never holds secrets — it only knows the API URL.

```
Browser ──HTTPS──> GitHub Pages (React build, config.js = API URL)
   │
   └──HTTPS + Bearer token──> API (FastAPI, Docker)  ──>  PostgreSQL
                                   ▲                       ▲
                     worker (python -m app.worker) ─────────┘
                     └─> Google APIs, Claude, DataForSEO, Shopify (read-only unless an approved change)
```

## 1. Backend + database (any Docker host: VPS, Railway, Render, Fly.io, Google Cloud Run + Cloud SQL)

### Option A — one VPS with Docker Compose (simplest)

```bash
git clone <your repo> && cd oakcraft-seo-intelligence
cp backend/.env.example backend/.env
python3 -c "import secrets;print(secrets.token_urlsafe(48))"              # → JWT_SECRET
python3 -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"   # → MASTER_KEY
# edit backend/.env: JWT_SECRET, MASTER_KEY, ADMIN_PASSWORD, FRONTEND_ORIGINS, FRONTEND_URL, GOOGLE_OAUTH_REDIRECT_URI
export POSTGRES_PASSWORD='a-long-random-password'
docker compose up -d --build
docker compose logs -f api worker
```

Put HTTPS in front of port 8000, e.g. Caddy:

```
api.your-domain.in {
    reverse_proxy 127.0.0.1:8000
}
```

### Option B — managed platform
- Create a managed **PostgreSQL** (16 recommended) and copy its URL into `DATABASE_URL`
  (format `postgresql+psycopg://user:pass@host:5432/db`).
- Deploy `backend/` twice from the same image:
  - **web**: default command (runs `alembic upgrade head`, then uvicorn on port 8000);
  - **worker**: `python -m app.worker` (exactly one instance).
- Set the environment variables from `.env.example` on both. Persist `DATA_DIR` (reports, backups) on a volume.

### After the first start
1. Open the app, sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD`, then **remove `ADMIN_PASSWORD` from the environment**.
2. Settings → Users: create accounts for the team (roles: admin / manager / analyst / viewer).
3. Settings → Connections: add credentials and **Test** each service (see CONNECTIONS.md).
4. Settings → Site: Search Console property (`sc-domain:oakcraft.in`) and GA4 property ID, lead events, cities.
5. Site Audit → Re-crawl now. Then Keywords → Discover keywords. Competitors → add and refresh.

## 2. Frontend on GitHub Pages
1. Push the repository to GitHub.
2. Repository → Settings → Pages → Source: **GitHub Actions**.
3. Settings → Secrets and variables → Actions → **Variables** → `API_BASE` = `https://api.your-domain.in`.
4. Push to `main` (or run the "Deploy frontend to GitHub Pages" workflow). The site appears at
   `https://<user>.github.io/<repo>/`.
5. Add that origin (no path) to `FRONTEND_ORIGINS` on the backend and the full URL to `FRONTEND_URL`.

You can also serve the built frontend from the backend host: build it (`npm run build`) and set
`FRONTEND_DIST=/path/to/frontend/dist`.

## 3. Scheduling
The worker queues jobs at these times (Asia/Kolkata, editable in Settings → Site → Schedule, restart the worker after
changing): daily 06:30, weekly Monday 07:00, monthly 1st 07:30. A queued job is unique per period, so redeploys,
restarts or two workers never create duplicate runs or duplicate scheduled reports. "Scan now" in the UI queues a run
that the worker starts within 15 seconds.

## 4. Backups
- The daily job writes a `pg_dump` (gzip) to `DATA_DIR/backups` and keeps `BACKUP_RETENTION_DAYS` days.
- Also enable your database host's automated backups/point-in-time recovery, and copy `DATA_DIR/backups` off-site.
- **Keep `MASTER_KEY` safe.** Without it, stored API credentials cannot be decrypted (you would re-enter them).

## 5. Upgrades
```bash
git pull && docker compose up -d --build     # api runs `alembic upgrade head` before starting
```
For schema changes during development: edit `app/models.py`, then
`alembic revision --autogenerate -m "describe change"` and commit the new file in `migrations/versions/`.

## 6. Enabling approval-based Shopify publishing (optional)
Read docs/APPROVAL_WORKFLOW.md first. Then set `CMS_PUBLISH_ENABLED=true`, connect Shopify with a custom-app token
that has `write_products` / `write_content`, and test the connection. Only SEO titles and meta descriptions of approved
proposals can be written; everything else stays manual.
