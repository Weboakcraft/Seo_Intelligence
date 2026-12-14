# Data accuracy policy

1. **No fabricated metrics.** If a source is not connected or returns an error, the value is shown as unavailable with
   the reason. Nothing is estimated to fill the gap.
2. **Every number shows its source and basis.**
   - *Verified*: Google Search Console, Google Analytics 4, PageSpeed Insights/CrUX, URL Inspection, the site crawl,
     Business Profile (authorised account).
   - *Estimate*: DataForSEO search volume, keyword difficulty, CPC, competitor traffic/keywords, backlink counts,
     spam scores. Never presented as Google Analytics data.
   - *Computed*: scores and counts calculated by the platform from the above (formulas in ARCHITECTURE.md).
   - *AI*: Claude-written text, always labelled; the assistant tags claims [Verified: …], [Estimate: …] or [AI recommendation].
3. **AI-suggested keywords carry no metrics** until a provider fills them.
4. **Brand facts guardrail.** Generated content may state only facts in Settings → Brand facts → Confirmed.
   Items under "To confirm" (warranty length, certifications, customer counts) are blocked and flagged by quality checks.
5. **Search Console delay** is handled explicitly (ranges end two days ago; Today/Yesterday labelled preliminary).
6. **Rankings** from the SERP provider (a location/device snapshot) and from Search Console (average position) are kept
   separate and never mixed.
7. **Test data** exists only inside the automated test suite and the watermarked layout sample; it is never loaded into
   a real deployment.
