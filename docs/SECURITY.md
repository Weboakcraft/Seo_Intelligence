# Security

| Control | Implementation |
|---|---|
| Authentication | Email + password (bcrypt, cost 12); JWT (HS256) sessions, 8 h default; token version per user so password change, role change, deactivation and "sign out everywhere" revoke sessions immediately |
| Brute force | 5 failed sign-ins → 15-minute lock; login rate limit 10/min per IP; constant-time response for unknown users |
| Authorisation | Roles: admin, manager, analyst, viewer. Server-side permission checks on every endpoint. Only admins approve/implement changes, manage users and credentials |
| API tokens | Read-only (viewer/analyst) tokens for integrations such as the Sheets mirror; only a SHA-256 hash is stored; revocable |
| Secrets | Provider credentials encrypted with Fernet (AES-128-CBC + HMAC) using `MASTER_KEY`; masked in the UI; never sent to the browser. `JWT_SECRET` and `MASTER_KEY` required in production (startup fails without them) |
| Frontend | No API keys; only the API URL in `config.js`. Token in sessionStorage (cleared with the tab). All AI/HTML content rendered through DOMPurify |
| OAuth | Google OAuth authorization-code flow with PKCE (S256) and a one-time state valid for 10 minutes |
| Transport & headers | HTTPS via reverse proxy; HSTS in production; `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`; `Cache-Control: no-store` on API responses; CORS limited to `FRONTEND_ORIGINS` |
| Input validation | Pydantic models with length limits on every body; 2 MB request cap; URLs validated |
| SSRF | User-supplied URLs must be http(s), may not contain credentials, and may not resolve to private, loopback, link-local or reserved addresses. Analysis/verification fetches are restricted to oakcraft.in |
| Rate limiting | Global 600/min per IP; AI 30/min, scans 6/min, page fetches 30/min per user. In-process limiter — use Redis if you run several API instances |
| Website safety | Read-only by default (`CMS_PUBLISH_ENABLED=false`); single fixed website; approval workflow (see APPROVAL_WORKFLOW.md); no endpoints exist for deleting pages, redirects, robots.txt or theme changes |
| Audit log | Every sign-in, failed sign-in, setting change, credential change, connection test, proposal action, report request, scan and backup — with user and IP |
| Monitoring | Unhandled errors stored (System → Errors) and optionally sent to Sentry (`SENTRY_DSN`); every external API call logged with status, latency, tokens/cost (System → API usage) |
| Backups | Daily pg_dump with retention; manual "Back up now" for admins |
| Docs | OpenAPI/Swagger UI disabled in production |

Checklist before going live:
- [ ] Strong `JWT_SECRET` and `MASTER_KEY` set; `MASTER_KEY` stored in a password manager
- [ ] `ADMIN_PASSWORD` removed from the environment after first sign-in
- [ ] HTTPS reverse proxy in front of the API; port 8000 not public
- [ ] `FRONTEND_ORIGINS` set to the exact GitHub Pages origin
- [ ] Shopify token read-only unless you deliberately enable approval-based publishing
- [ ] Database host backups enabled
