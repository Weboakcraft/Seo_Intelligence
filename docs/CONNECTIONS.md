# Connecting data sources

Credentials are entered in **Settings → Connections** (admin only), encrypted with `MASTER_KEY`, and never returned to the
browser. Each service is marked **connected** only after its **Test** button makes a real API call that succeeds.
If a service is not connected, every screen and report says so — nothing is filled in with guesses.

| Service | Used for | What the test does |
|---|---|---|
| Google Search Console | clicks, impressions, CTR, position, queries, pages, devices, countries, URL Inspection | lists properties and checks the configured one is visible to the service account |
| Google Analytics 4 | organic sessions, users, engagement, key events, lead events, revenue | runs a 1-row report on the property |
| PageSpeed Insights | Lighthouse scores, Core Web Vitals (field data from CrUX) | runs a mobile test of the home page |
| Claude API | content, proposals, explanations, assistant, summaries | sends a 5-token message |
| DataForSEO | SERP rankings, keyword volume/difficulty/intent, competitors, backlinks, Google Maps | reads account balance |
| Google Business Profile | business info, reviews | refreshes the OAuth token and lists account/location |
| Shopify Admin API | read resources; approved SEO title/meta writes | reads shop name and granted scopes |
| SMTP | emailing weekly/monthly PDFs | logs in to the mail server (no email is sent) |

## Google Search Console + GA4 (one service account)
1. Google Cloud Console → create/select a project → **APIs & Services → Enable APIs**: *Google Search Console API*,
   *Google Analytics Data API*, *PageSpeed Insights API*.
2. **IAM & Admin → Service accounts → Create** (no roles needed) → Keys → Add key → JSON. Download it.
3. Search Console → oakcraft.in property → Settings → Users and permissions → **Add user**: the service-account email,
   permission *Restricted* (read-only is enough).
4. GA4 → Admin → Property access management → **Add**: the service-account email, role *Viewer*.
5. In the app: Connections → Google → paste the JSON → Save → **Test Google Search Console** and **Test Google Analytics 4**.
6. Settings → Site: Search Console property exactly as shown in GSC (`sc-domain:oakcraft.in` for a domain property,
   or `https://oakcraft.in/`), GA4 property ID (numbers from GA4 → Admin → Property details).
7. Lead events: list the GA4 event names that mean an enquiry (e.g. `generate_lead`, `form_submit`, `whatsapp_click`).

> Search Console data has a ~2-day delay; the dashboard ends date ranges accordingly and marks "Today/Yesterday" as
> preliminary. The Search Console API does not expose the total indexed-page count, so "Indexed pages" shows pages with
> impressions plus a URL-Inspection sample — labelled as such.

## PageSpeed Insights
Create an API key (APIs & Services → Credentials → API key, restrict it to the PageSpeed Insights API) and save it,
or test without a key (low shared quota). Audits measure home + one collection, product and article page.

## Claude API
console.anthropic.com → API keys → create → paste. Default model `claude-sonnet-5-5` (change in the same form).

## DataForSEO
dataforseo.com → API access → login + password. Rankings use the **Google SERP API** (licensed; Google is never scraped).
Backlink features need the separate **Backlinks API** subscription. Location names for rank tracking are set in
Settings → Site → Rank locations (default India and "New Delhi,Delhi,India"); use `GET /api/rankings/locations?q=delhi`
to look up exact names. Costs are logged per call in System → API usage.

## Google Business Profile
1. Request **Business Profile API** access for your Cloud project (Google approval required), then enable
   *My Business Account Management API*, *My Business Business Information API* and *Google My Business API*.
2. APIs & Services → Credentials → OAuth client ID (Web application) with redirect URI =
   `GOOGLE_OAUTH_REDIRECT_URI` (e.g. `https://api.your-domain.in/api/oauth/google/callback`).
3. In the app: save client ID + secret → **Connect with Google (OAuth)** → sign in with the Google account that manages
   the Oakcraft profile. The refresh token is stored encrypted; the connection is tested automatically.

## Shopify (optional, approval-based publishing)
Shopify admin → Settings → Apps and sales channels → Develop apps → Create app → Admin API scopes:
`read_products`, `read_content` (read-only) — add `write_products`, `write_content` only if you will enable
approval-based publishing of SEO titles/meta descriptions. Install → copy the Admin API access token (`shpat_…`) and
the `xxxx.myshopify.com` domain. API version defaults to `2026-10` (change it in the form if Shopify reports it unsupported).

## SMTP (optional)
Use the marketing@oakcraft.in mailbox's SMTP settings (for Google Workspace: smtp.gmail.com, port 587, an app password).
Enable "Send report emails" in Settings → Site.
