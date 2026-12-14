"""Master dashboard. Every metric carries its source and basis; unavailable metrics say why — nothing is fabricated."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..errors import AppError
from ..integrations.base import is_connected, service_statuses
from ..models import (ActionItem, Alert, ApiCache, AuditRun, BacklinkSnapshot, ChangeProposal, Issue, Keyword,
                      MetricDaily, RankSnapshot)
from . import analytics as an
from .audit_engine import latest_audit, score_band
from .issue_catalog import TECHNICAL_CATEGORIES

GSC = "Google Search Console"
GA4 = "Google Analytics 4 (Organic Search channel)"


def card(key, label, value=None, *, previous=None, source="", basis="verified", available=True, reason="",
         fmt="number", extra=None):
    ch = an.pct(value, previous) if (value is not None and previous not in (None, 0)) else None
    if key == "position" and ch is not None:
        ch = -ch  # lower position is better
    return {"key": key, "label": label, "value": value, "previous": previous, "change_pct": ch, "source": source,
            "basis": basis, "available": available and value is not None, "reason": reason, "format": fmt, **(extra or {})}


def na(key, label, reason, source):
    return card(key, label, None, source=source, available=False, reason=reason)


def _err(e: Exception) -> str:
    return e.message if isinstance(e, AppError) else f"{e.__class__.__name__}: {e}"


def build(db: Session, preset: str = "30d", start: str | None = None, end: str | None = None) -> dict:
    rng = an.resolve_range(preset, start, end)
    cards, charts, notes = [], {}, [rng["note"]]

    # ---- audit-based
    audit = latest_audit(db)
    if audit:
        prev_a = (db.query(AuditRun).filter(AuditRun.status == "completed", AuditRun.id < audit.id)
                  .order_by(AuditRun.id.desc()).first())
        cards.append(card("health", "SEO Health Score", audit.overall_score, previous=prev_a.overall_score if prev_a else None,
                          source=f"Site audit #{audit.id} ({audit.finished_at:%d %b %Y %H:%M} UTC)", basis="computed",
                          fmt="score", extra={"band": score_band(audit.overall_score),
                                              "formula": (audit.summary or {}).get("score_formula")}))
        tech = db.query(Issue).filter(Issue.audit_id == audit.id, Issue.severity.in_(("critical", "high")),
                                      Issue.category.in_(TECHNICAL_CATEGORIES)).count()
        cards.append(card("tech_errors", "Technical Errors", tech, source=f"Site audit #{audit.id} (critical + high)",
                          basis="verified"))
    else:
        cards.append(na("health", "SEO Health Score", "No completed site audit yet — run 'Scan now'.", "Site audit"))
        cards.append(na("tech_errors", "Technical Errors", "No completed site audit yet.", "Site audit"))

    # ---- GSC
    if is_connected(db, "gsc"):
        try:
            if not db.query(MetricDaily).filter_by(source="gsc").first():
                an.sync_gsc(db, days=120)
            cur = an.gsc_totals(db, rng["start"], rng["end"], rng["fresh"])
            prev = an.gsc_totals(db, rng["prev_start"], rng["prev_end"])
            cards += [card("clicks", "Organic Clicks", cur["clicks"], previous=prev["clicks"], source=GSC),
                      card("impressions", "Organic Impressions", cur["impressions"], previous=prev["impressions"], source=GSC),
                      card("position", "Average Position", round(cur["position"], 1) if cur["impressions"] else None,
                           previous=round(prev["position"], 1) if prev["impressions"] else None, source=GSC, fmt="decimal"),
                      card("ctr", "Organic CTR", round(cur["ctr"] * 100, 2), previous=round(prev["ctr"] * 100, 2),
                           source=GSC, fmt="percent")]
            rc = an.ranking_counts(db, rng["start"], rng["end"])
            rp = an.ranking_counts(db, rng["prev_start"], rng["prev_end"])
            cards += [card("ranking_keywords", "Total Ranking Keywords", rc["total"], previous=rp["total"],
                           source=GSC + " (queries with impressions)"),
                      card("top3", "Top 3 Keywords", rc["top3"], previous=rp["top3"], source=GSC + " (avg position ≤ 3)"),
                      card("top10", "Top 10 Keywords", rc["top10"], previous=rp["top10"], source=GSC + " (avg position ≤ 10)")]
            pages = an.gsc_rows(db, rng["start"], rng["end"], ["page"], limit=5000, fresh=rng["fresh"])
            insp = (audit.summary or {}).get("url_inspection", {}) if audit else {}
            cards.append(card("indexed", "Indexed Pages", len([p for p in pages if p["impressions"] > 0]), source=GSC +
                              " — pages with impressions (Search Console API does not expose the full index count)",
                              extra={"inspection": {"indexed": insp.get("indexed"), "inspected": insp.get("inspected")}}))
            charts.update(_gsc_charts(db, rng))
        except Exception as e:
            for k, l in (("clicks", "Organic Clicks"), ("impressions", "Organic Impressions"), ("position", "Average Position"),
                         ("ctr", "Organic CTR"), ("ranking_keywords", "Total Ranking Keywords"), ("top3", "Top 3 Keywords"),
                         ("top10", "Top 10 Keywords"), ("indexed", "Indexed Pages")):
                cards.append(na(k, l, f"Search Console error: {_err(e)}", GSC))
    else:
        for k, l in (("clicks", "Organic Clicks"), ("impressions", "Organic Impressions"), ("position", "Average Position"),
                     ("ctr", "Organic CTR"), ("ranking_keywords", "Total Ranking Keywords"), ("top3", "Top 3 Keywords"),
                     ("top10", "Top 10 Keywords"), ("indexed", "Indexed Pages")):
            cards.append(na(k, l, "Google Search Console not connected.", GSC))

    # ---- GA4
    if is_connected(db, "ga4"):
        try:
            if not db.query(MetricDaily).filter_by(source="ga4").first():
                an.sync_ga4(db, days=120)
            cur = an.ga4_totals(db, rng["start"], rng["end"])
            prev = an.ga4_totals(db, rng["prev_start"], rng["prev_end"])
            cards += [card("visitors", "Organic Visitors", cur["users"], previous=prev["users"], source=GA4),
                      card("leads", "Organic Leads", cur["leads"] if cur["lead_events_configured"] else None,
                           previous=prev["leads"], source=GA4 + f" — events: {', '.join(cur['lead_events_configured'])}",
                           reason="" if cur["lead_events_configured"] else "No lead events configured in Settings."),
                      card("conversions", "Organic Conversions", cur["key_events"], previous=prev["key_events"],
                           source=GA4 + " — key events")]
            charts["ga4_sessions"] = {"day": an.series(db, "ga4", "sessions", rng["start"], rng["end"], "day"),
                                      "source": GA4}
        except Exception as e:
            for k, l in (("visitors", "Organic Visitors"), ("leads", "Organic Leads"), ("conversions", "Organic Conversions")):
                cards.append(na(k, l, f"GA4 error: {_err(e)}", GA4))
    else:
        for k, l in (("visitors", "Organic Visitors"), ("leads", "Organic Leads"), ("conversions", "Organic Conversions")):
            cards.append(na(k, l, "Google Analytics 4 not connected.", GA4))

    # ---- backlinks (provider estimates)
    snap = db.query(BacklinkSnapshot).order_by(BacklinkSnapshot.taken_at.desc()).first()
    if snap:
        prev_s = db.query(BacklinkSnapshot).filter(BacklinkSnapshot.id < snap.id).order_by(BacklinkSnapshot.id.desc()).first()
        src = f"DataForSEO Backlinks (estimate, {snap.taken_at:%d %b %Y})"
        cards += [card("backlinks", "Total Backlinks", snap.summary.get("backlinks"),
                       previous=prev_s.summary.get("backlinks") if prev_s else None, source=src, basis="estimate"),
                  card("ref_domains", "Referring Domains", snap.summary.get("referring_domains"),
                       previous=prev_s.summary.get("referring_domains") if prev_s else None, source=src, basis="estimate")]
    else:
        reason = "No backlink data yet — run a backlink refresh." if is_connected(db, "dataforseo") else "DataForSEO not connected."
        cards += [na("backlinks", "Total Backlinks", reason, "DataForSEO Backlinks"),
                  na("ref_domains", "Referring Domains", reason, "DataForSEO Backlinks")]

    open_tasks = db.query(ActionItem).filter(ActionItem.status.in_(("Pending", "In Progress"))).count()
    cards.append(card("opportunities", "SEO Opportunities", open_tasks, source="Action plan (open tasks)", basis="computed"))

    order = ["health", "clicks", "impressions", "position", "ctr", "ranking_keywords", "top3", "top10", "indexed",
             "visitors", "backlinks", "ref_domains", "tech_errors", "opportunities", "leads", "conversions"]
    cards.sort(key=lambda c: order.index(c["key"]) if c["key"] in order else 99)

    charts["health_history"] = [{"id": a.id, "day": a.finished_at.isoformat() + "Z", "overall": a.overall_score,
                                 "health": a.health_score, "technical": a.technical_score}
                                for a in db.query(AuditRun).filter_by(status="completed").order_by(AuditRun.id.desc()).limit(30)][::-1]
    charts["tracked_rank_trend"] = _tracked_trend(db, rng)
    pending = db.query(ChangeProposal).filter(ChangeProposal.approval_status.in_(("Pending", "Revision Requested"))).count()
    alerts = db.query(Alert).order_by(Alert.ts.desc()).limit(8).all()
    summ = db.get(ApiCache, "ai:daily_summary")
    from .automation import schedule_info
    return {"range": {"start": str(rng["start"]), "end": str(rng["end"]), "preset": preset, "note": rng["note"],
                      "prev_start": str(rng["prev_start"]), "prev_end": str(rng["prev_end"])},
            "cards": cards, "charts": charts, "notes": notes, "connections": service_statuses(db),
            "schedule": schedule_info(db), "pending_approvals": pending,
            "top_keywords": _top_keywords(db),
            "alerts": [{"id": a.id, "ts": a.ts.isoformat() + "Z", "kind": a.kind, "severity": a.severity, "title": a.title,
                        "read": a.is_read} for a in alerts],
            "ai_daily_summary": summ.payload if summ else None,
            "audit": {"id": audit.id, "pages": audit.pages_crawled, "finished_at": audit.finished_at.isoformat() + "Z",
                      "by_severity": (audit.summary or {}).get("by_severity"),
                      "by_category": (audit.summary or {}).get("by_category")} if audit else None}


def _gsc_charts(db: Session, rng: dict) -> dict:
    s, e = rng["start"], rng["end"]
    long_s = e - timedelta(days=364)
    out = {"traffic": {"day": an.series(db, "gsc", "clicks", s, e, "day"),
                       "week": an.series(db, "gsc", "clicks", long_s, e, "week"),
                       "month": an.series(db, "gsc", "clicks", long_s, e, "month"), "source": GSC},
           "impressions": {"day": an.series(db, "gsc", "impressions", s, e, "day"),
                           "month": an.series(db, "gsc", "impressions", long_s, e, "month"), "source": GSC},
           "ctr": {"day": an.series(db, "gsc", "ctr", s, e, "day"), "source": GSC},
           "position": {"day": an.series(db, "gsc", "position", s, e, "day"), "source": GSC}}
    out["countries"] = {"rows": sorted(an.gsc_rows(db, s, e, ["country"], limit=250, fresh=rng["fresh"]),
                                       key=lambda r: -r["clicks"])[:12], "source": GSC}
    out["devices"] = {"rows": an.gsc_rows(db, s, e, ["device"], limit=10, fresh=rng["fresh"]), "source": GSC}
    perf = an.pages_performance(db, rng, limit=10)
    out["top_pages"] = {"rows": perf["top"], "source": GSC}
    out["underperforming_pages"] = {"rows": perf["underperforming"], "source": GSC}
    return out


def _tracked_trend(db: Session, rng: dict) -> list[dict]:
    rows = (db.query(RankSnapshot.day, func.avg(RankSnapshot.position), func.count(RankSnapshot.id))
            .filter(RankSnapshot.source == "dataforseo", RankSnapshot.position.isnot(None),
                    RankSnapshot.day >= rng["start"] - timedelta(days=60))
            .group_by(RankSnapshot.day).order_by(RankSnapshot.day).all())
    return [{"day": d.isoformat(), "avg_position": round(float(p), 1), "keywords": n} for d, p, n in rows]


def _top_keywords(db: Session) -> list[dict]:
    kws = (db.query(Keyword).filter(Keyword.gsc_position.isnot(None)).order_by(Keyword.gsc_clicks.desc().nullslast())
           .limit(8).all())
    out = []
    for k in kws:
        out.append({"keyword": k.keyword, "gsc_position": k.gsc_position, "serp_position": k.serp_position,
                    "clicks": k.gsc_clicks, "volume": k.search_volume,
                    "volume_label": "estimate" if k.search_volume is not None else "n/a"})
    return out
