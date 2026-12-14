# Testing

```bash
cd backend
pip install -r requirements-dev.txt
pytest -q                                                    # SQLite
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/test pytest -q   # PostgreSQL
python tests/visual/render_sample_pdf.py /tmp/layout.pdf    # PDF layout check (watermarked TEST DATA)
```

The suite crawls `tests/fixture_site` — a small Shopify-style website served on 127.0.0.1 with deliberate problems
(missing/long titles, duplicate metas, multiple H1s, missing ALT, a 500 KB image, broken internal and external links,
301→302 redirect chain, 404, canonical to a 404, noindex page in the sitemap, robots-blocked sitemap URL, invalid sitemap
file, orphan pages, uppercase/underscore URLs, invalid JSON-LD, incomplete Product schema, no Organization schema,
missing viewport, collection-scoped product links, parameter links). External APIs are simulated with
`httpx.MockTransport` so parsing, retries and failure handling are tested without credentials. Test-only overrides
(`TEST_SITE_URL`, `ALLOW_PRIVATE_FETCH`) are refused in production.

## Results in the build environment (14 Dec 2026)

| Area | Result |
|---|---|
| Automated tests | **59 passed on SQLite, 59 passed on PostgreSQL 16** |
| Crawler & audit | all 30 planted issue types detected; no false positives on the clean product page; robots.txt-blocked page never fetched |
| Approval workflow | version/hash-bound approval; edit voids approval; high-risk typed confirmation; admin-only approval; automation can never implement; manual package → applied → live verification (pass and fail cases); Shopify path writes only `metafieldsSet` title/description |
| Scheduler | duplicate scheduled runs impossible; overlap blocked; transient errors retried (3×), non-transient not retried; disconnected sources skipped; stale runs recovered; IST schedule |
| Reports | all 20 section headings + "Page X of Y" in the PDF; XLSX + CSV exports; no duplicate scheduled report; stress test with 3,000 issues / 300 keywords / 120 proposals renders cleanly (60+ pages, full appendix, 3,001-row Excel sheet) |
| Security | lockout, rate limits, RBAC matrix, fixed website, credentials never returned, session revocation, read-only API tokens, SSRF guard, production secret enforcement |
| Integrations (simulated) | GSC connect/fail, GA4, Claude (incl. fenced JSON), DataForSEO (retry on 503, SERP parsing, error codes), PageSpeed parsing → Core Web Vitals issues, Shopify URL mapping |
| Migrations | `alembic upgrade head` + `alembic check` → no drift |
| Production start | `APP_ENV=production` on PostgreSQL after migrations: API healthy, site fixed to oakcraft.in, Swagger disabled, HSTS on, admin bootstrap + login OK, worker schedules daily/weekly/monthly in IST; startup refused when `JWT_SECRET` is missing. (The Docker image itself was not built — no Docker daemon in the build environment; CI builds and tests the code on every push.) |
| Frontend | production build OK; all 22 routes load in headless Chrome with no console errors; approval workflow (edit → approve → implement → verify; high-risk confirmation) clicked through; dark, light and 390 px mobile layouts reviewed |

## Not testable in the build environment
The build sandbox could not reach oakcraft.in or Google/Anthropic/DataForSEO, so these need to be run after deployment
with your credentials (each has a **Test** button that records the result):
- live crawl of oakcraft.in (Site Audit → Re-crawl now)
- Search Console, GA4, PageSpeed, Claude, DataForSEO, Business Profile, Shopify and SMTP connection tests
- first scheduled daily/weekly/monthly runs (Automation page shows history, logs and failures)
