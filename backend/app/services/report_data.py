"""Assembles the data snapshot behind every report. Each section declares availability and its source;
missing data is reported as missing, never filled in."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..errors import AppError
from ..integrations.base import is_connected, service_statuses
from ..models import (ActionItem, AuditRun, ChangeProposal, Competitor, ContentPiece, Issue, Keyword, Report, utcnow)
from . import analytics as an
from . import issue_catalog as cat
from .approvals import overall_state
from .audit_engine import score_band

SECTIONS = [
    ("executive_summary", "Executive Summary"), ("seo_health", "SEO Health Score"), ("organic_traffic", "Organic Traffic"),
    ("search_performance", "Google Search Performance"), ("keyword_rankings", "Keyword Ranking Analysis"),
    ("keyword_opportunities", "Keyword Opportunities"), ("technical_audit", "Technical SEO Audit"),
    ("website_speed", "Website Speed"), ("backlinks", "Backlink Analysis"), ("competitors", "Competitor Comparison"),
    ("top_pages", "Top Performing Pages"), ("underperforming_pages", "Underperforming Pages"),
    ("content_analysis", "Content Analysis"), ("local_seo", "Local SEO"), ("critical_issues", "Critical Issues"),
    ("pending_approvals", "Pending Approvals"), ("implemented_changes", "Implemented Changes"),
    ("action_plan", "Next 30-Day Action Plan"), ("ai_recommendations", "AI Recommendations"),
]


def period_for(kind: str, ref: date | None = None, start: str | None = None, end: str | None = None) -> tuple[date, date]:
    t = ref or an.today_ist()
    if kind == "daily":
        d = t - timedelta(days=1)
        return d, d
    if kind == "weekly":
        last_sun = t - timedelta(days=t.weekday() + 1)
        return last_sun - timedelta(days=6), last_sun
    if kind == "monthly":
        first_this = t.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        return last_prev.replace(day=1), last_prev
    if kind in ("custom", "audit"):
        if start and end:
            s, e = date.fromisoformat(start), date.fromisoformat(end)
            if s > e:
                raise AppError("Start date is after end date.")
            return s, e
        return t - timedelta(days=30), t - timedelta(days=1)
    raise AppError(f"Unknown report kind {kind}")


def _na(reason: str, source: str = "") -> dict:
    return {"available": False, "reason": reason, "source": source}


def _safe(fn, source: str):
    try:
        return fn()
    except AppError as e:
        return _na(e.message, source)
    except Exception as e:  # report generation must not die because one source failed
        return _na(f"{e.__class__.__name__}: {e}", source)


def audit_for_period(db: Session, end: date) -> AuditRun | None:
    cutoff = datetime.combine(end + timedelta(days=1), datetime.min.time())
    a = (db.query(AuditRun).filter(AuditRun.status == "completed", AuditRun.finished_at < cutoff)
         .order_by(AuditRun.id.desc()).first())
    return a or db.query(AuditRun).filter_by(status="completed").order_by(AuditRun.id.desc()).first()


def build(db: Session, kind: str, start: date, end: date) -> dict:
    n = (end - start).days + 1
    rng = {"start": start, "end": end, "prev_start": start - timedelta(days=n), "prev_end": start - timedelta(days=1),
           "fresh": end >= an.today_ist() - timedelta(days=2), "days": n,
           "note": "Search Console data for the last 2–3 days can still change." if end >= an.today_ist() - timedelta(days=3) else ""}
    audit = audit_for_period(db, end)
    prev_audit = (db.query(AuditRun).filter(AuditRun.status == "completed", AuditRun.id < audit.id)
                  .order_by(AuditRun.id.desc()).first()) if audit else None
    d: dict = {"meta": {"kind": kind, "period_start": str(start), "period_end": str(end), "days": n,
                        "previous_period": f"{rng['prev_start']} to {rng['prev_end']}",
                        "generated_at": utcnow().isoformat() + "Z", "site": "https://oakcraft.in/",
                        "connections": {s["service"]: s["status"] for s in service_statuses(db)},
                        "audit_id": audit.id if audit else None, "data_note": rng["note"]}}

    # ---------------------------------------------------------------- KPIs
    kpis = []
    if is_connected(db, "gsc"):
        g = _safe(lambda: {"cur": an.gsc_totals(db, start, end, rng["fresh"]), "prev": an.gsc_totals(db, rng["prev_start"], rng["prev_end"])}, "GSC")
        if "cur" in g:
            for k, label, mult, dec in (("clicks", "Organic clicks", 1, 0), ("impressions", "Impressions", 1, 0),
                                         ("ctr", "CTR %", 100, 2), ("position", "Avg position", 1, 1)):
                kpis.append({"label": label, "current": round(g["cur"][k] * mult, dec), "previous": round(g["prev"][k] * mult, dec),
                             "change_pct": an.pct(g["cur"][k], g["prev"][k]), "source": "Google Search Console", "basis": "verified",
                             "lower_is_better": k == "position"})
    if is_connected(db, "ga4"):
        g = _safe(lambda: {"cur": an.ga4_totals(db, start, end), "prev": an.ga4_totals(db, rng["prev_start"], rng["prev_end"])}, "GA4")
        if "cur" in g:
            for k, label in (("sessions", "Organic sessions"), ("users", "Organic visitors"), ("leads", "Organic leads"),
                             ("key_events", "Organic conversions"), ("revenue", "Organic revenue (₹)")):
                kpis.append({"label": label, "current": round(g["cur"][k] or 0, 2), "previous": round(g["prev"][k] or 0, 2),
                             "change_pct": an.pct(g["cur"][k] or 0, g["prev"][k] or 0), "source": "Google Analytics 4",
                             "basis": "verified"})
    if audit:
        kpis.insert(0, {"label": "SEO health score", "current": audit.overall_score,
                        "previous": prev_audit.overall_score if prev_audit else None,
                        "change_pct": an.pct(audit.overall_score, prev_audit.overall_score) if prev_audit else None,
                        "source": f"Site audit #{audit.id}", "basis": "computed"})
    d["kpis"] = kpis

    # ---------------------------------------------------------------- health
    if audit:
        hist = db.query(AuditRun).filter_by(status="completed").order_by(AuditRun.id.desc()).limit(12).all()[::-1]
        d["seo_health"] = {"available": True, "source": f"Site audit #{audit.id} ({audit.finished_at:%d %b %Y})",
                           "overall": audit.overall_score, "health": audit.health_score, "technical": audit.technical_score,
                           "band": score_band(audit.overall_score), "pages_crawled": audit.pages_crawled,
                           "by_severity": (audit.summary or {}).get("by_severity", {}),
                           "drivers": (audit.summary or {}).get("score_drivers", [])[:10],
                           "formula": (audit.summary or {}).get("score_formula"),
                           "history": [{"label": a.finished_at.strftime("%d %b"), "overall": a.overall_score,
                                        "technical": a.technical_score} for a in hist],
                           "previous": {"overall": prev_audit.overall_score, "id": prev_audit.id} if prev_audit else None}
    else:
        d["seo_health"] = _na("No completed site audit.", "Site audit")

    # ---------------------------------------------------------------- traffic & search
    if is_connected(db, "gsc"):
        d["organic_traffic"] = _safe(lambda: {
            "available": True, "source": "Google Search Console (clicks)" + (" + Google Analytics 4" if is_connected(db, "ga4") else ""),
            "clicks_daily": an.series(db, "gsc", "clicks", start, end, "day"),
            "clicks_daily_prev": an.series(db, "gsc", "clicks", rng["prev_start"], rng["prev_end"], "day"),
            "sessions_daily": an.series(db, "ga4", "sessions", start, end, "day") if is_connected(db, "ga4") else [],
            "monthly": an.series(db, "gsc", "clicks", end - timedelta(days=364), end, "month"),
            "channels": _channels(db, start, end) if is_connected(db, "ga4") else []}, "GSC")
        def sp():
            cmp = an.compare_periods(db, {**rng, "preset": "custom"})
            q = an.gsc_rows(db, start, end, ["query"], limit=5000, fresh=rng["fresh"])
            return {"available": True, "source": "Google Search Console", "comparison": cmp.get("gsc"),
                    "findings": cmp.get("findings", []),
                    "top_queries": sorted(q, key=lambda r: -r["clicks"])[:25],
                    "devices": an.gsc_rows(db, start, end, ["device"], limit=10, fresh=rng["fresh"]),
                    "countries": sorted(an.gsc_rows(db, start, end, ["country"], limit=250, fresh=rng["fresh"]),
                                        key=lambda r: -r["clicks"])[:10],
                    "ranking_counts": an.ranking_counts(db, start, end)}
        d["search_performance"] = _safe(sp, "GSC")
        pp = _safe(lambda: an.pages_performance(db, {**rng}, limit=20), "GSC")
        d["top_pages"] = {"available": True, "source": "Google Search Console", "rows": pp["top"]} if "top" in pp else pp
        d["underperforming_pages"] = ({"available": True, "source": "Google Search Console", "rows": pp["underperforming"]}
                                      if "underperforming" in pp else pp)
    else:
        for k in ("organic_traffic", "search_performance", "top_pages", "underperforming_pages"):
            d[k] = _na("Google Search Console not connected.", "Google Search Console")

    # ---------------------------------------------------------------- keywords
    from .rankings import summary as rank_summary
    tracked = db.query(Keyword).filter_by(is_tracked=True).count()
    if tracked:
        rk = {"available": True, "tracked": tracked, "sources": {}}
        for src in ("dataforseo", "gsc"):
            if (src == "dataforseo" and is_connected(db, "dataforseo")) or (src == "gsc" and is_connected(db, "gsc")):
                s = rank_summary(db, source=src, device="desktop")
                rk["sources"][src] = {k: s[k] for k in ("source_label", "location", "device", "buckets", "improved",
                                                        "declined", "new", "lost")}
                rk["sources"][src]["rows"] = [{k: r[k] for k in ("keyword", "position", "change_1d", "change_7d", "change_30d")}
                                              for r in s["keywords"]][:60]
        if not rk["sources"]:
            rk = _na("No ranking source connected (DataForSEO or Search Console).", "Rank tracker")
        d["keyword_rankings"] = rk
    else:
        d["keyword_rankings"] = _na("No keywords are being tracked yet.", "Rank tracker")
    kws = db.query(Keyword).filter(Keyword.opportunity_score.isnot(None)).order_by(Keyword.opportunity_score.desc()).limit(25).all()
    d["keyword_opportunities"] = ({"available": True, "source": "Keyword engine (volume/difficulty = DataForSEO estimates; "
                                   "positions = Search Console)",
                                   "rows": [{"keyword": k.keyword, "volume": k.search_volume, "difficulty": k.keyword_difficulty,
                                             "intent": k.intent, "position": k.gsc_position, "score": k.opportunity_score,
                                             "partial": k.opportunity_partial, "action": k.recommended_action,
                                             "target_url": k.target_url} for k in kws]}
                                  if kws else _na("No scored keywords yet — run keyword discovery.", "Keyword engine"))

    # ---------------------------------------------------------------- audit details
    if audit:
        issues = db.query(Issue).filter_by(audit_id=audit.id).all()
        grouped: dict[str, list] = defaultdict(list)
        for i in issues:
            grouped[i.code].append(i)
        rows = []
        for code, items in grouped.items():
            c = cat.get(code)
            rows.append({"code": code, "issue": c["name"], "category": cat.CATEGORIES[c["category"]], "severity": c["severity"],
                         "priority": min(i.priority for i in items), "pages": len({i.url for i in items}),
                         "fix": c["solution"], "example": items[0].url})
        sev_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        rows.sort(key=lambda r: (sev_order[r["severity"]], -r["pages"]))
        by_cat = Counter()
        for i in issues:
            by_cat[cat.CATEGORIES[i.category]] += 1
        d["technical_audit"] = {"available": True, "source": f"Site audit #{audit.id}", "issue_types": rows,
                                "by_category": dict(by_cat), "total": len(issues),
                                "technical": {k: (audit.technical or {}).get(k) for k in
                                              ("status_codes", "canonicals", "crawl_budget_recommendations", "sitemaps",
                                               "robots", "viewport_coverage", "indexable_pages", "html_pages")},
                                "url_inspection": (audit.summary or {}).get("url_inspection", {})}
        d["critical_issues"] = {"available": True, "source": f"Site audit #{audit.id}",
                                "rows": [{"issue": i.name, "severity": i.severity, "priority": i.priority, "url": i.url,
                                          "fix": cat.get(i.code)["solution"]}
                                         for i in sorted(issues, key=lambda i: (sev_order[i.severity], i.code))
                                         if i.severity in ("critical", "high")][:150]}
        if kind == "audit":
            d["full_issue_list"] = [{"id": f"ISS-{i.id:06d}", "issue": i.name, "category": cat.CATEGORIES[i.category],
                                     "severity": i.severity, "priority": i.priority, "url": i.url,
                                     "fix": cat.get(i.code)["solution"]}
                                    for i in sorted(issues, key=lambda i: (sev_order[i.severity], i.code, i.url))]
        psi = (audit.summary or {}).get("pagespeed") or []
        d["website_speed"] = ({"available": True, "source": "Google PageSpeed Insights (Lighthouse lab + CrUX field data)",
                               "rows": psi} if psi else _na("PageSpeed Insights not connected or no results in the latest audit.",
                                                            "PageSpeed Insights"))
        thin = len({i.url for i in issues if i.code == "THIN_CONTENT"})
        dup = len({i.url for i in issues if i.code == "DUPLICATE_CONTENT"})
        notitle = len({i.url for i in issues if i.code in ("TITLE_MISSING", "META_DESC_MISSING")})
    else:
        for k in ("technical_audit", "critical_issues"):
            d[k] = _na("No completed site audit.", "Site audit")
        d["website_speed"] = _na("No completed site audit.", "PageSpeed Insights")
        thin = dup = notitle = None
    pieces = db.query(ContentPiece).filter(ContentPiece.created_at >= datetime.combine(start, datetime.min.time()),
                                           ContentPiece.created_at < datetime.combine(end + timedelta(days=1), datetime.min.time())).all()
    d["content_analysis"] = {"available": audit is not None or bool(pieces), "source": "Site audit + Content Studio",
                             "thin_pages": thin, "duplicate_pages": dup, "pages_missing_title_or_meta": notitle,
                             "drafts_created": [{"topic": p.topic, "type": p.content_type, "status": p.status,
                                                 "keyword": p.primary_keyword} for p in pieces][:30],
                             "reason": "" if (audit or pieces) else "No audit or content activity."}

    # ---------------------------------------------------------------- backlinks / competitors / local
    from .backlinks import overview as bl_overview
    bo = bl_overview(db)
    d["backlinks"] = {**bo, "source": bo.get("label", "DataForSEO Backlinks")} if bo.get("available") else _na(bo["reason"], "DataForSEO Backlinks")
    comps = db.query(Competitor).filter(Competitor.updated_at.isnot(None)).limit(3).all()
    if comps:
        from .competitors import comparison
        cmpd = _safe(lambda: comparison(db, [c.id for c in comps]), "DataForSEO")
        d["competitors"] = {"available": "columns" in cmpd, "source": "DataForSEO Labs (estimates)",
                            "columns": [{k: v for k, v in c.items() if k != "top_pages"} for c in cmpd.get("columns", [])],
                            "counts": (cmpd.get("overlap") or {}).get("counts"),
                            "top_opportunities": (cmpd.get("overlap") or {}).get("top_opportunities", [])[:15],
                            "reason": cmpd.get("reason", "")}
    else:
        d["competitors"] = _na("No competitor data yet — add competitors and refresh (needs DataForSEO).", "DataForSEO")
    from .local_seo import overview as local_overview
    lo = _safe(lambda: local_overview(db), "Local SEO")
    d["local_seo"] = ({"available": True, "source": "Site crawl, Google Maps via DataForSEO, Business Profile",
                       "cities": [{"city": c["city"], "dedicated_pages": c["dedicated_pages"],
                                   "maps_position": (c["maps"] or {}).get("oakcraft_position"),
                                   "maps_checked": bool((c["maps"] or {}).get("results")),
                                   "keywords": len(c["keywords"]), "recommendation": (c["recommendations"] or [""])[0]}
                                  for c in lo["cities"]],
                       "reviews": lo.get("review_stats"), "gbp_connected": lo["gbp"]["connected"]}
                      if "cities" in lo else lo)

    # ---------------------------------------------------------------- approvals & changes
    props = db.query(ChangeProposal).all()
    pend = [p for p in props if overall_state(p) in ("Pending", "Approved")]
    d["pending_approvals"] = {"available": True, "source": "Approval Centre",
                              "rows": [{"id": p.change_code, "type": p.change_type, "url": p.url, "state": overall_state(p),
                                        "risk": p.risk_level, "priority": p.priority, "proposed": p.proposed_value[:160],
                                        "created": p.created_at.strftime("%d %b %Y")} for p in
                                       sorted(pend, key=lambda p: (["Critical", "High", "Medium", "Low"].index(p.priority)
                                                                   if p.priority in ("Critical", "High", "Medium", "Low") else 4, p.id))][:80],
                              "total": len(pend)}
    s_dt, e_dt = datetime.combine(start, datetime.min.time()), datetime.combine(end + timedelta(days=1), datetime.min.time())
    impl = [p for p in props if overall_state(p) in ("Implemented", "Verified", "Failed") and
            ((p.implemented_at and s_dt <= p.implemented_at < e_dt) or (p.verified_at and s_dt <= p.verified_at < e_dt))]
    d["implemented_changes"] = {"available": True, "source": "Approval Centre (verified against the live site)",
                                "rows": [{"id": p.change_code, "type": p.change_type, "url": p.url, "state": overall_state(p),
                                          "approved_by": p.approved_by, "value": p.approved_value[:160],
                                          "verified": p.verified_at.strftime("%d %b %Y") if p.verified_at else "—",
                                          "observed": str((p.verification_detail or {}).get("observed", ""))[:120]}
                                         for p in impl], "total": len(impl)}

    # ---------------------------------------------------------------- plan & AI
    tasks = (db.query(ActionItem).filter(ActionItem.status.in_(("Pending", "In Progress")))
             .order_by(ActionItem.priority_score.desc()).limit(20).all())
    d["action_plan"] = {"available": bool(tasks), "source": "Action plan (priority-ranked)",
                        "reason": "" if tasks else "No open tasks.",
                        "rows": [{"task": t.task_code, "priority": t.priority, "category": t.category, "problem": t.problem,
                                  "action": t.recommended_action[:240], "basis": t.evidence_basis,
                                  "week": 1 + min(3, i // 5)} for i, t in enumerate(tasks)]}
    d["executive_summary"], d["ai_recommendations"] = _summaries(db, d)
    return d


def _channels(db: Session, start: date, end: date) -> list[dict]:
    rows = an.ga4_rows(db, start, end, ["sessionDefaultChannelGroup"], ["sessions"], organic=False, limit=20)
    return [{"channel": r["sessionDefaultChannelGroup"], "sessions": r["sessions"]} for r in rows]


def _summaries(db: Session, d: dict) -> tuple[dict, dict]:
    bullets = []
    for k in d["kpis"]:
        if k.get("change_pct") is not None:
            better = (k["change_pct"] < 0) if k.get("lower_is_better") else (k["change_pct"] > 0)
            bullets.append(f"{k['label']}: {k['current']} vs {k['previous']} ({'+' if k['change_pct'] > 0 else ''}{k['change_pct']}%, "
                           f"{'improved' if better else 'declined' if k['change_pct'] else 'flat'}) [Verified: {k['source']}]")
        elif k.get("current") is not None:
            bullets.append(f"{k['label']}: {k['current']} [{k['source']}]")
    ta = d.get("technical_audit", {})
    if ta.get("available"):
        crit = [r for r in ta["issue_types"] if r["severity"] in ("critical", "high")][:3]
        for r in crit:
            bullets.append(f"Priority issue: {r['issue']} on {r['pages']} URL(s) [Verified: site crawl]")
    pa = d.get("pending_approvals", {})
    if pa.get("total"):
        bullets.append(f"{pa['total']} website change(s) waiting for approval or implementation.")
    ic = d.get("implemented_changes", {})
    if ic.get("total"):
        v = sum(1 for r in ic["rows"] if r["state"] == "Verified")
        bullets.append(f"{ic['total']} change(s) implemented this period, {v} verified on the live site.")
    rule = {"available": True, "kind": "rule", "source": "Computed from the data in this report", "bullets": bullets or
            ["Not enough data yet: connect Search Console / GA4 and run a site scan."]}
    if not is_connected(db, "claude"):
        recs = [f"{r['task']} ({r['priority']}): {r['action']}" for r in d.get("action_plan", {}).get("rows", [])[:8]]
        return rule, {"available": bool(recs), "kind": "rule", "source": "Action plan (Claude not connected)",
                      "items": recs, "reason": "" if recs else "Claude not connected and no open tasks."}
    import json as _json
    from ..integrations.claude import Claude
    from .prompts import EVIDENCE_RULES, system_base
    compact = {k: v for k, v in d.items() if k not in ("full_issue_list",)}
    prompt = ("Write the executive summary and final recommendations for this Oakcraft SEO report. " + EVIDENCE_RULES +
              '\nReturn JSON: {"summary": [str] (5–7 bullets, each with its basis label), "recommendations": '
              '[{"title": str, "detail": str, "priority": "High|Medium|Low", "basis": str}] (6–10 items)}'
              "\nREPORT DATA:\n" + _json.dumps(compact, default=str, ensure_ascii=False)[:90000])
    try:
        with Claude(db) as c:
            out = c.complete_json(system_base(db), prompt, max_tokens=4000)
        return ({"available": True, "kind": "ai", "source": "Claude, from the verified data in this report",
                 "bullets": out.get("summary") or rule["bullets"]},
                {"available": True, "kind": "ai", "source": "Claude (AI recommendations)",
                 "items": [f"{r.get('title')} ({r.get('priority')}): {r.get('detail')} [{r.get('basis', 'AI recommendation')}]"
                           for r in out.get("recommendations") or []]})
    except Exception as e:
        rule["note"] = f"AI summary unavailable ({e}); rule-based summary shown."
        recs = [f"{r['task']} ({r['priority']}): {r['action']}" for r in d.get("action_plan", {}).get("rows", [])[:8]]
        return rule, {"available": bool(recs), "kind": "rule", "source": "Action plan", "items": recs}


def compare_reports(a: Report, b: Report) -> dict:
    ka = {k["label"]: k for k in (a.data or {}).get("kpis", [])}
    kb = {k["label"]: k for k in (b.data or {}).get("kpis", [])}
    rows = []
    for label in list(dict.fromkeys(list(ka) + list(kb))):
        va, vb = (ka.get(label) or {}).get("current"), (kb.get(label) or {}).get("current")
        rows.append({"metric": label, "older": va, "newer": vb,
                     "change_pct": an.pct(vb, va) if isinstance(va, (int, float)) and isinstance(vb, (int, float)) else None})
    ia = {r["code"]: r["pages"] for r in ((a.data or {}).get("technical_audit") or {}).get("issue_types", [])}
    ib = {r["code"]: r["pages"] for r in ((b.data or {}).get("technical_audit") or {}).get("issue_types", [])}
    issues = [{"code": c, "issue": cat.CATALOG[c]["name"] if c in cat.CATALOG else c, "older": ia.get(c, 0), "newer": ib.get(c, 0)}
              for c in sorted(set(ia) | set(ib)) if ia.get(c, 0) != ib.get(c, 0)]
    return {"older": {"id": a.id, "kind": a.kind, "period": f"{a.period_start} – {a.period_end}"},
            "newer": {"id": b.id, "kind": b.kind, "period": f"{b.period_start} – {b.period_end}"},
            "kpis": rows, "issue_changes": issues}
