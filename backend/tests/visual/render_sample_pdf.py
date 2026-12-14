"""Layout QA only: renders the PDF template with SYNTHETIC numbers and a 'TEST DATA' watermark on every page,
so designers can review charts/tables without live connections. Never use the output as an Oakcraft report.

    python tests/visual/render_sample_pdf.py /tmp/layout-test.pdf
"""
import os
import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("OAKCRAFT_NO_APP", "1")
os.environ.setdefault("DATA_DIR", "/tmp/oak-layout")
from app.services import pdf  # noqa: E402
from app.services.issue_catalog import CATALOG, CATEGORIES  # noqa: E402

random.seed(7)
T = "test"
d0 = date(2026, 11, 1)
days = [{"period": (d0 + timedelta(days=i)).isoformat(), "value": 40 + random.randint(-12, 18) + i} for i in range(30)]
prev = [{"period": (d0 - timedelta(days=30 - i)).isoformat(), "value": 35 + random.randint(-10, 12)} for i in range(30)]
issues = [{"code": c, "issue": v["name"], "category": CATEGORIES[v["category"]], "severity": v["severity"], "priority": "P2",
           "pages": random.randint(1, 120), "fix": v["solution"], "example": f"https://example.test/products/item-{i}"}
          for i, (c, v) in enumerate(list(CATALOG.items())[:28])]
data = {
    "meta": {"kind": "monthly", "period_start": "2026-11-01", "period_end": "2026-11-30", "previous_period": "2026-10-02 to 2026-10-31",
             "generated_at": "2026-12-01T02:00:00Z", "site": "https://example.test/", "watermark": "TEST DATA — NOT OAKCRAFT FIGURES",
             "connections": {"gsc": "connected", "ga4": "connected", "pagespeed": "connected", "claude": "connected",
                             "dataforseo": "connected", "gbp": "not_configured", "shopify": "not_configured", "smtp": "not_configured"}},
    "kpis": [{"label": "SEO health score", "current": 68, "previous": 61, "change_pct": 11.5, "source": "Site audit #12", "basis": "computed"},
             {"label": "Organic clicks", "current": 1840, "previous": 1610, "change_pct": 14.3, "source": "Google Search Console"},
             {"label": "Impressions", "current": 98200, "previous": 91000, "change_pct": 7.9, "source": "Google Search Console"},
             {"label": "CTR %", "current": 1.87, "previous": 1.77, "change_pct": 5.6, "source": "Google Search Console"},
             {"label": "Avg position", "current": 18.4, "previous": 19.9, "change_pct": -7.5, "source": "Google Search Console", "lower_is_better": True},
             {"label": "Organic sessions", "current": 2210, "previous": 2040, "change_pct": 8.3, "source": "Google Analytics 4"},
             {"label": "Organic leads", "current": 37, "previous": 41, "change_pct": -9.8, "source": "Google Analytics 4"},
             {"label": "Organic revenue (₹)", "current": 412500, "previous": 365000, "change_pct": 13.0, "source": "Google Analytics 4"}],
    "executive_summary": {"available": True, "source": T, "bullets": ["[Verified: Search Console] Clicks rose 14.3% to 1,840.",
                          "[Verified: site crawl] 112 product pages are missing meta descriptions.", "[AI recommendation] Fix titles on the 20 highest-impression collection pages first."]},
    "seo_health": {"available": True, "source": T, "overall": 68, "health": 66, "technical": 74, "band": "Fair", "pages_crawled": 486,
                   "by_severity": {"critical": 1, "high": 64, "medium": 410, "low": 233}, "previous": {"overall": 61, "id": 11},
                   "history": [{"label": f"{i+1:02d} Nov", "overall": 55 + i, "technical": 66 + i // 2} for i in range(12)],
                   "drivers": [{"name": v["issue"], "severity": v["severity"], "pages": v["pages"], "penalty": round(random.uniform(1, 9), 2)} for v in issues[:8]],
                   "formula": "Health = 100·e^(−penalty/80) …"},
    "organic_traffic": {"available": True, "source": T, "clicks_daily": days, "clicks_daily_prev": prev, "sessions_daily": days,
                        "monthly": [{"period": f"2026-{m:02d}", "value": 900 + m * 80} for m in range(1, 12)],
                        "channels": [{"channel": c, "sessions": n} for c, n in (("Organic Search", 2210), ("Direct", 1400), ("Paid Search", 900))]},
    "search_performance": {"available": True, "source": T, "comparison": {"current": {"clicks": 1840, "impressions": 98200, "ctr": 0.0187, "position": 18.4},
                           "previous": {"clicks": 1610, "impressions": 91000, "ctr": 0.0177, "position": 19.9},
                           "change_pct": {"clicks": 14.3, "impressions": 7.9, "ctr": 5.6, "position": -7.5}},
                           "findings": [{"basis": "verified", "text": "About 120 extra clicks came from higher impressions."}],
                           "top_queries": [{"query": f"sample query {i}", "clicks": 200 - i * 7, "impressions": 3000 - i * 90, "ctr": 0.05, "position": 3 + i * 0.7} for i in range(25)],
                           "devices": [{"device": "MOBILE", "clicks": 1200}, {"device": "DESKTOP", "clicks": 600}, {"device": "TABLET", "clicks": 40}],
                           "countries": [{"country": c, "clicks": n} for c, n in (("ind", 1700), ("are", 40), ("usa", 30), ("gbr", 20))],
                           "ranking_counts": {"total": 2140, "top3": 61, "top10": 240, "top20": 610}},
    "keyword_rankings": {"available": True, "tracked": 40, "sources": {"dataforseo": {"source_label": "DataForSEO Google SERP", "location": "Delhi", "device": "desktop",
                         "buckets": {"top3": 4, "top10": 12, "top20": 22, "top100": 35, "not_ranking": 5}, "improved": [1] * 9, "declined": [1] * 4, "new": [1], "lost": [],
                         "rows": [{"keyword": f"tracked keyword {i}", "position": i + 1, "change_1d": random.choice([-2, 0, 1, None]), "change_7d": 2, "change_30d": -1} for i in range(40)]}}},
    "keyword_opportunities": {"available": True, "source": T, "rows": [{"keyword": f"opportunity keyword {i}", "volume": 2400 - i * 50, "difficulty": 20 + i,
                              "intent": "commercial", "position": 11.5, "score": 90 - i, "partial": i % 4 == 0, "action": "Strengthen the collection page with a buying-guide section.", "target_url": ""} for i in range(20)]},
    "technical_audit": {"available": True, "source": T, "issue_types": issues, "total": 708,
                        "by_category": {CATEGORIES[k]: random.randint(5, 160) for k in list(CATEGORIES)[:9]},
                        "technical": {"crawl_budget_recommendations": ["38 internal links point to /collections/…/products/… URLs.", "12 sitemap URLs redirect."]},
                        "url_inspection": {"inspected": 40, "indexed": 33}},
    "website_speed": {"available": True, "source": T, "rows": [{"url": "https://example.test/", "strategy": s, "performance": p, "seo": 92,
                      "lab": {"lcp_ms": 4100, "cls": 0.08}, "field": {"page": {"lcp_ms": {"p75": 3600}, "inp_ms": {"p75": 240}, "cls": {"p75": 0.05}}}}
                      for s, p in (("mobile", 47), ("desktop", 82))]},
    "backlinks": {"available": True, "source": T, "summary": {"backlinks": 1840, "referring_domains": 212, "rank": 180, "backlinks_spam_score": 8,
                  "broken_backlinks": 14, "anchor_mix": {"branded": 900, "url": 500, "keyword / other": 300, "generic": 140}}, "flagged": 6,
                  "referring_domains": [{"domain": f"site{i}.example", "rank": 300 - i * 9, "backlinks": 20 - i // 2, "spam_score": i % 7} for i in range(20)]},
    "competitors": {"available": True, "source": T, "columns": [{"domain": d, "is_own": i == 0, "overview": {"organic_keywords": 1200 * (i + 1), "estimated_traffic": 900 * (i + 1), "top3": 30 * (i + 1), "top10": 120 * (i + 1)},
                    "backlinks": {"backlinks": 2000 * (i + 1), "referring_domains": 150 * (i + 1)}} for i, d in enumerate(("example.test", "competitor-a.test", "competitor-b.test", "competitor-c.test"))],
                    "counts": {"shared": 210, "missing": 340, "untapped": 1200, "weak": 90, "strong": 60, "unique": 120},
                    "top_opportunities": [{"keyword": f"gap keyword {i}", "volume": 5000 - i * 200, "positions": {"example.test": None, "competitor-a.test": 3, "competitor-b.test": 8, "competitor-c.test": None}} for i in range(12)]},
    "top_pages": {"available": True, "source": T, "rows": [{"page": f"https://example.test/collections/a-very-long-collection-handle-number-{i}", "clicks": 300 - i * 12, "impressions": 9000 - i * 300, "ctr": 0.033, "position": 6.2} for i in range(15)]},
    "underperforming_pages": {"available": True, "source": T, "rows": [{"page": f"https://example.test/products/p-{i}", "clicks": 3, "impressions": 2400, "ctr": 0.001, "position": 9.4,
                              "reasons": ["CTR 0.1% is less than half the typical 2.0% for position 9", "striking distance (avg position 9.4)"]} for i in range(10)]},
    "content_analysis": {"available": True, "source": T, "thin_pages": 46, "duplicate_pages": 12, "pages_missing_title_or_meta": 112,
                         "drafts_created": [{"topic": "How to choose an ergonomic office chair", "type": "buying_guide", "status": "approval_requested", "keyword": "ergonomic office chair"}]},
    "local_seo": {"available": True, "source": T, "cities": [{"city": c, "dedicated_pages": i % 2, "maps_position": (i + 2) if i % 3 else None, "maps_checked": True, "keywords": 4,
                  "recommendation": f"No page targets {c}. Consider a {c} page only with genuinely local content."} for i, c in enumerate(("Delhi", "New Delhi", "Gurgaon", "Noida", "Faridabad", "Ghaziabad"))],
                  "reviews": {"count": 132, "average": 4.4, "unanswered": 9}, "gbp_connected": True},
    "critical_issues": {"available": True, "source": T, "rows": [{"issue": "404 / 4xx page", "severity": "high", "priority": "P1", "url": f"https://example.test/products/removed-item-{i}", "fix": "Restore or 301-redirect."} for i in range(30)]},
    "pending_approvals": {"available": True, "source": T, "total": 14, "rows": [{"id": f"CHG-{i:05d}", "type": "seo_title", "url": f"https://example.test/products/p{i}", "state": "Pending", "risk": "low", "priority": "High", "proposed": "Ergonomic Mesh Office Chair with Lumbar Support | Brand", "created": "28 Nov 2026"} for i in range(14)]},
    "implemented_changes": {"available": True, "source": T, "total": 3, "rows": [{"id": f"CHG-{i:05d}", "type": "meta_description", "url": f"https://example.test/collections/c{i}", "state": "Verified", "approved_by": "admin@example.test", "value": "…", "verified": "29 Nov 2026", "observed": "match"} for i in range(3)]},
    "action_plan": {"available": True, "source": T, "rows": [{"task": f"SEO-{i:05d}", "priority": "P1" if i < 4 else "P2", "category": "On-Page Content", "problem": "Missing meta description — 112 URL(s) affected.", "action": "Write a 120–155 character description per page.", "basis": "verified", "week": 1 + min(3, i // 5)} for i in range(18)]},
    "ai_recommendations": {"available": True, "kind": "ai", "source": T, "items": [f"Recommendation {i}: a specific, prioritised action. [AI recommendation]" for i in range(8)]},
}
out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/layout-test.pdf"
print(pdf.render(data, out), "pages ->", out)
