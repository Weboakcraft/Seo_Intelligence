# Approval workflow (strict approval mode)

The AI and the scheduler **may**: crawl, analyse, research, generate content, prepare proposals, write reports.
They **may not**: approve, implement, publish, delete, redirect, change robots.txt/sitemaps/canonicals/URLs, or disavow.
`approvals.implement()` refuses any automated actor (`system`, `scheduler`, `ai`) — this is covered by a test.

## Lifecycle

```
issue / on-page analysis / content draft / manual
        │  AI or rule prepares an exact change
        ▼
 Pending ──Edit──► new version (v+1, new hash) ──► Pending      (any earlier approval becomes void)
   │  ├─Request AI revision──► new version by Claude ──► Pending
   │  ├─Save for later
   │  └─Reject ──► Rejected
   ▼ Approve (admin; must match the exact version + SHA-256 content hash on screen)
 Approved
   │  high/critical risk?  ──► typed confirmation "CONFIRM CHG-00012" for the same version
   ▼ Implement (admin)
   ├─ SEO title / meta description + CMS_PUBLISH_ENABLED=true + Shopify connected
   │     → written via Shopify metafieldsSet (global.title_tag / description_tag), previous value kept for rollback
   │     → Implemented → live page checked → Verified (re-checked daily for 48 h for storefront cache)
   └─ everything else → Manual Action Required → download implementation package (exact value, where, steps)
         → person applies it in Shopify → "I applied it — verify" → live page checked → Verified or Failed
```

States shown in the Approval Centre: **Pending, Approved, Rejected, In Progress, Implemented, Failed, Verified**
(plus the approval sub-states *Saved for Later* and *Revision Requested*).

## Risk levels

| Change type | Risk | Via API? |
|---|---|---|
| SEO title, meta description, ALT text | low | title/meta only (approved, flag on) |
| H1, content, schema, internal links | medium | no — manual |
| canonical, noindex, redirect, URL change, disavow | high — needs typed confirmation | no — manual |
| robots.txt, sitemap | critical — needs typed confirmation | no — manual |

## What gets stored
Every event (created, edited, approved, rejected, revision requested, confirmed, implementation started,
implemented, failed, marked applied, verified, verification failed) with actor, time, version and the proposed value
at that version. Approved value, approver, approval time, confirmation, implementation time, verification evidence
(what was observed on the live page) and the rollback value are kept on the proposal. The audit log records the same
actions with the user's IP.

## Verification rules
- title: approved text appears in `<title>` (themes may append the shop name)
- meta description: exact match (whitespace/entities normalised)
- H1: one H1 equals the approved text
- ALT text: the targeted image has the approved alt
- canonical: `<link rel=canonical>` equals the approved URL
- noindex: meta robots / X-Robots-Tag state matches
- schema: a JSON-LD block of the approved `@type` exists
- redirect: old URL returns 301/308 to the approved target
- robots.txt: every approved line is present
- content: the first sentence of the approved content is on the page
- disavow: cannot be verified automatically — recorded as *Implemented* (never *Verified*) after the person confirms the upload

Reports include *Pending approvals* and *Implemented changes* (with verification result) for the period.
