# OAKCRAFT SEO INTELLIGENCE AI

An AI-powered SEO department for **one website only: https://oakcraft.in/** (Oakcraft Furniture, Delhi).
It crawls and audits the site, researches keywords, tracks Google rankings, analyses competitors and backlinks,
writes SEO content, prepares fixes, generates branded PDF/Excel/CSV reports and monitors performance on a schedule.

**Strict approval mode:** the AI and the scheduler can only *propose* changes. Nothing on the live website changes
without an explicit, version-bound admin approval; high-risk changes need a second typed confirmation; and nothing
is reported as done until it has been verified on the live page.

| Setting | Configuration |
|---|---|
| Website | https://oakcraft.in/ (fixed in code — cannot be changed in the app) |
| Website limit | One website only (competitors are research-only) |
| AI engine | Claude API (Anthropic) |
| Frontend | React + Vite + Chart.js, deployed to GitHub Pages |
| Backend | Python, FastAPI, REST |
| Database | PostgreSQL (Alembic migrations) |
| Analytics | Google Search Console + Google Analytics 4 (+ PageSpeed Insights, Business Profile) |
| SEO data provider | DataForSEO (rankings via licensed SERP API, keyword metrics, competitors, backlinks, Maps) |
| Reports | PDF + Excel + CSV (daily, weekly, monthly, custom, complete audit) |
| Optimization | Approval required (Shopify SEO title/meta via API only after approval; everything else manual + verified) |
| Automation | Separate worker process: daily / weekly / monthly jobs, Scan now, retries, logs |
| Access | Admin-controlled (admin / manager / analyst / viewer) |

---

## What is in this repository

```
backend/                 FastAPI app, worker, services, integrations, Alembic migrations, tests
  app/main.py            API entry point (security headers, CORS, rate limiting, error handling)
  app/worker.py          separate scheduled-job process (python -m app.worker)
  app/integrations/      Google (GSC, GA4), PageSpeed, Claude, DataForSEO, Business Profile, Shopify, SMTP
  app/services/          crawler, audit engine, approvals, keywords, rankings, competitors, backlinks,
                         content studio, on-page optimizer, local SEO, analytics, assistant, reports, PDF, automation
  app/routers/           REST endpoints (121)
  migrations/            Alembic (PostgreSQL schema)
  tests/                 59 automated tests + a Shopify-style fixture website with planted SEO problems
frontend/                React + Vite single-page app (dark/light, responsive, 20 screens)
apps-script/             Optional Google Sheets mirror (read-only, daily)
docs/                    Architecture, deployment, connections, approval workflow, security, data policy, testing
docker-compose.yml       PostgreSQL + API + worker
.github/workflows/       CI (tests on SQLite + PostgreSQL, migration drift check, frontend build) and Pages deploy
```

## Modules

1. **Dashboard** — 16 KPI cards (each with source and basis), traffic (daily/weekly/monthly), ranking trend, impressions, CTR, top/underperforming pages, devices, countries, SEO health history, last sync, next scan, connection status, AI daily summary. Date filters: Today, Yesterday, 7D, 30D, 90D, 6M, 12M, Custom.
2. **Site audit** — polite crawler (robots.txt respected, crawl limit, no private areas) with 60+ checks: titles, metas, H1–H3, ALT text, image size, duplicate/thin content, broken internal/external links, redirect chains/loops, 4xx/5xx, canonicals, noindex, robots.txt, XML sitemaps, orphan pages, URL structure, HTTPS/HSTS/mixed content, viewport/mobile, JavaScript-rendering heuristics, structured data (Product/Organization/Breadcrumb), Core Web Vitals (PageSpeed), Google index status (URL Inspection). Every issue has an ID, URL, description, SEO impact, severity, priority, Shopify-specific fix, AI explanation, proposed change, approval and verification status.
3. **Approval Centre** — versioned proposals with existing vs proposed value, reason, SEO benefit, potential risk, URL, priority; Approve / Reject / Edit / Request AI revision / Save for later / Preview (Google snippet) / History. States: Pending, Approved, Rejected, In Progress, Implemented, Failed, Verified.
4. **Keyword research** — Claude ideas + DataForSEO metrics + Search Console positions; commercial, transactional, informational, long-tail, local, product, buyer-intent, competitor and low-competition views; opportunity score, suggested content, priority, tracking.
5. **Rank tracker** — daily positions via DataForSEO (locations × devices, competitors from the same SERP) and Search Console average positions (desktop/mobile), shown separately; top 3/10/20/100, improvements, declines, new, lost, alerts.
6. **Competitors** — Oakcraft vs up to 3 competitors (estimates, clearly labelled), keyword overlap (shared, missing, weak, strong, untapped, unique), gap keywords, top pages, AI strategy.
7. **Backlinks** — summary, history, new/lost, anchor mix, referring domains, suspicious-link flags, link opportunities from competitors, outreach history, approved-only disavow file (never submitted automatically).
8. **Content Studio** — blogs, buying guides, product/category descriptions, landing and local pages, FAQs, metas, ALT text; generate, rewrite, improve existing page, compare versions, save draft, request approval; keyword-stuffing and unconfirmed-claim checks.
9. **On-page optimizer** — score, findings, Search Console queries, AI-improved title/meta/H1/headings/content/schema, Before vs After, proposals.
10. **Technical SEO centre** — sitemaps, robots.txt, canonicals, redirects, schema coverage, Core Web Vitals, mobile/JS, indexing, duplicate URLs, internal link architecture, crawl-budget advice, technical score and issue history.
11. **Local SEO** — Delhi NCR + major cities: location pages, Google Maps visibility, Business Profile info and reviews, directory listing NAP checks, per-city recommendations.
12. **Search & Analytics** — GSC + GA4 (organic sessions, users, engagement, key events, lead events, organic revenue), period comparisons and a data-backed explanation of traffic changes.
13. **AI assistant** — Claude grounded in the platform's stored data; labels every claim Verified / Estimate / AI recommendation; conversation history; downloadable analysis.
14. **Action plan** — tasks with ID, category, problem, action, priority, status, dates, before/after, expected benefit, actual result; top 10 daily; audit tasks auto-close when the next audit confirms the fix.
15. **Reports** — 20-section branded PDF + XLSX + CSV; daily/weekly/monthly/custom/complete-audit; online view; historical comparison; no duplicate scheduled reports; optional email to marketing@oakcraft.in.
16. **Automation** — daily, weekly and monthly jobs, Scan now, scan history, last/next scan, failed-task logs, retries.
17. **Security** — bcrypt passwords, JWT sessions with revocation, lockout, RBAC, Fernet-encrypted credentials, OAuth (PKCE) for Business Profile, rate limiting, input validation, SSRF protection, audit log, error monitoring, API usage monitoring, backups.

## Quick start (local)

```bash
# backend (SQLite for a quick local try; PostgreSQL in production)
cd backend
pip install -r requirements-dev.txt
ADMIN_EMAIL=admin@oakcraft.in ADMIN_PASSWORD='Choose-A-Strong-Pass1!' RUN_JOBS_IN_API=true \
FRONTEND_ORIGINS=http://localhost:5173 uvicorn app.main:app --reload
# second terminal (only needed when RUN_JOBS_IN_API=false): python -m app.worker

# frontend
cd frontend && npm install && npm run dev      # http://localhost:5173 (API_BASE in public/config.js)
```

Then: **Settings → Connections** → add credentials → **Test** each service → **Settings → Site** → set the Search Console property and GA4 property ID → **Site Audit → Re-crawl now**.

Production deployment: see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Status — what is verified and what needs your accounts

Verified in the build environment (see [docs/TESTING.md](docs/TESTING.md)):
- 59 automated tests pass on **SQLite and PostgreSQL 16**: security, crawler + audit (30 planted issue types detected, no false positives on a clean page), approval workflow, scheduler, reports (incl. a 3,000-issue stress PDF), provider parsing, API end-to-end.
- Alembic migration matches the models (`alembic check`).
- All 22 frontend routes load in headless Chrome with no console errors; approval workflow clicked through in the UI.

Needs your accounts / environment (cannot be done without your credentials):
- Live crawl of oakcraft.in and **real connection tests** for Search Console, GA4, PageSpeed, Claude, DataForSEO, Business Profile and Shopify. Integrations show **connected** only after their test passes in your deployment.
- Hosting the backend + PostgreSQL and publishing the frontend to your GitHub Pages.
