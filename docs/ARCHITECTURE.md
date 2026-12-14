# Architecture

## Findings from inspecting oakcraft.in (14 Dec 2026)
- Platform: **Shopify** (`/collections/`, `/products/`, `/pages/`, `/blogs/`, `/policies/`, Shopify CDN assets).
  Hosting/CDN: Shopify. robots.txt and sitemap.xml are Shopify-generated (sitemap index → products, pages,
  collections, blogs sitemaps).
- Navigation: OakLuxe Signature, OakCraft Core, Bulk Order (`/pages/office-chair-manufacturer`), Export & International;
  collections such as `/collections/chairs`, `/mesh-series`, `/leatherette-office-chairs`, `/best-selling-products`,
  `/home-bar-seating`; product pages for the Cyclone, Hurricane, Matrix, Gloster, Majesty, Harmony and Oakluxe ranges.
- Home title "Oakcraft: Ergonomic Office Chairs Direct From Our Delhi Factory"; H1 "Find the right office chair for how
  you work". Contact numbers +91 99107 59285 (sales) and +91 87005 40830; contact@oakcraft.in.
- The home meta description claims BIFMA/ISO certification and a 3-year warranty. Your existing SEO-agent notes mark
  both as **to confirm**, so the Content Studio is configured to block these claims until you confirm them in
  Settings → Brand facts.

Consequences for the design: fix instructions are written for Shopify admin; Shopify-specific checks are included
(`/collections/…/products/…` duplicate links, canonicalised variants, paginated collections); the only safe write
integration is the Shopify Admin API for SEO title/meta (global metafields), everything else is applied manually and verified.

## Components

```
frontend (React/Vite, GitHub Pages) ── REST/JSON + Bearer ──► FastAPI app (app/main.py)
                                                              ├─ routers/      core · seo · research · ai
                                                              ├─ services/     business logic (no HTTP)
                                                              ├─ integrations/ external APIs (usage-logged, retried)
                                                              └─ SQLAlchemy ──► PostgreSQL
worker (app/worker.py, APScheduler) ── queues daily/weekly/monthly runs, executes the DB job queue ──┘
```

- **Job queue in the database** (`job_runs`): the API inserts *queued* runs (Scan now), the worker claims them
  atomically and runs one at a time. Scheduled runs use a unique `(job, period)` key → no duplicate runs or reports.
  Stale runs (no heartbeat for 3 h) are recovered as failed; failed scheduled runs are re-queued hourly (max 3).
- **Integrations** share one client base: credentials loaded from the encrypted store, retries with back-off for
  429/5xx/network errors, every call logged to `api_usage` (status, latency, tokens or cost).
- **Data provenance**: `metric_daily` only holds Google data (GSC/GA4); provider estimates live on keyword, competitor and
  backlink rows with a `source`/label; AI text is always labelled. The dashboard and PDF print the source next to every
  number and show "not available" when a source is missing.

## Database (39 tables, Alembic migration `0001`)
users, api_tokens, audit_logs, credentials, service_status, oauth_states, settings, data_sync, api_usage, error_events,
audit_runs, crawled_pages, issues, psi_results, url_inspections, metric_daily, api_cache, keywords, competitors,
rank_snapshots, gap_keywords, alerts, backlink_snapshots, backlinks, disavow_candidates, outreach, content_pieces,
content_versions, onpage_analyses, local_listings, reviews, change_proposals, change_events, action_items, reports,
job_runs, job_logs, chat_sessions, chat_messages.

## Scores
- **Health score** = 100·e^(−penalty/80). Each issue type adds severity weight (critical 12, high 6, medium 3, low 1)
  × (0.35 + 0.65 × share of HTML pages affected; site-wide issues count as 100%).
- **Technical score**: same formula, technical categories only.
- **Overall SEO health** = 80% health + 20% PageSpeed mobile performance of the home page (when PageSpeed is connected).
- Bands: Excellent 90–100, Good 75–89, Fair 50–74, Poor 25–49, Critical 0–24.
- **Keyword opportunity** (0–100) = weighted volume (log), inverse difficulty, intent and current position (striking
  distance 11–20 scores highest); marked *partial* when inputs are missing.
