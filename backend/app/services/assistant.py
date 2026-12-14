"""Claude-powered SEO assistant grounded in the platform's own stored data, with conversation history."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from ..errors import NotConnected, NotFound
from ..integrations.base import is_connected, service_statuses
from ..models import (ActionItem, Alert, ApiCache, BacklinkSnapshot, ChangeProposal, ChatMessage, ChatSession,
                      Competitor, GapKeyword, Issue, Keyword, Report, utcnow)
from . import analytics as an
from .approvals import overall_state
from .audit_engine import latest_audit
from .prompts import EVIDENCE_RULES, system_base

QUICK_PROMPTS = [
    "Analyse my complete website.", "Find the biggest SEO problems.", "What should I fix first?",
    "Which keywords should I target?", "Why is my traffic declining?", "Which page needs optimization?",
    "Find competitor keyword gaps.", "Generate a monthly SEO strategy.", "Prepare a 30-day action plan.",
    "Prepare a 90-day growth strategy.", "Explain my latest PDF report.", "Show all pending approvals.",
    "Which SEO changes have been implemented?", "What should my SEO team do today?",
]


def build_context(db: Session) -> tuple[dict, list[str]]:
    ctx: dict = {"connections": {s["service"]: s["status"] for s in service_statuses(db)}}
    sources = []
    a = latest_audit(db)
    if a:
        top = {}
        for i in db.query(Issue).filter_by(audit_id=a.id):
            t = top.setdefault(i.code, {"issue": i.name, "severity": i.severity, "priority": i.priority, "urls": []})
            if len(t["urls"]) < 5:
                t["urls"].append(i.url)
            t["count"] = t.get("count", 0) + 1
        ctx["site_audit"] = {"source": f"Verified: site crawl #{a.id} on {a.finished_at:%Y-%m-%d}",
                             "overall_score": a.overall_score, "health_score": a.health_score,
                             "technical_score": a.technical_score, "pages_crawled": a.pages_crawled,
                             "issues_by_severity": (a.summary or {}).get("by_severity"),
                             "issues": sorted(top.values(), key=lambda x: (x["priority"], -x["count"]))[:30],
                             "pagespeed": (a.summary or {}).get("pagespeed"),
                             "crawl_budget": (a.technical or {}).get("crawl_budget_recommendations")}
        sources.append(f"Site audit #{a.id}")
    if is_connected(db, "gsc"):
        try:
            rng = an.resolve_range("30d")
            cmp = an.compare_periods(db, rng)
            ctx["search_console_30d_vs_previous"] = {"source": "Verified: Google Search Console", **cmp}
            q = an.gsc_rows(db, rng["start"], rng["end"], ["query"], limit=5000)
            ctx["top_queries"] = sorted(q, key=lambda r: -r["clicks"])[:25]
            ctx["striking_distance_queries"] = sorted([r for r in q if 8 <= r["position"] <= 20 and r["impressions"] >= 30],
                                                      key=lambda r: -r["impressions"])[:25]
            ctx["pages"] = an.pages_performance(db, rng, limit=10)
            sources.append("Google Search Console")
        except Exception as e:
            ctx["search_console_error"] = str(e)
    if is_connected(db, "ga4"):
        try:
            rng = an.resolve_range("30d")
            ctx["ga4_organic_30d"] = {"source": "Verified: Google Analytics 4",
                                      "current": an.ga4_totals(db, rng["start"], rng["end"]),
                                      "previous": an.ga4_totals(db, rng["prev_start"], rng["prev_end"])}
            sources.append("Google Analytics 4")
        except Exception as e:
            ctx["ga4_error"] = str(e)
    kws = db.query(Keyword).order_by(Keyword.opportunity_score.desc().nullslast()).limit(40).all()
    if kws:
        ctx["keywords"] = [{"keyword": k.keyword, "volume_estimate": k.search_volume, "difficulty_estimate": k.keyword_difficulty,
                            "intent": k.intent, "gsc_position_verified": k.gsc_position, "serp_position": k.serp_position,
                            "opportunity": k.opportunity_score, "target_url": k.target_url, "tracked": k.is_tracked}
                           for k in kws]
        sources.append("Keyword database")
    gaps = db.query(GapKeyword).order_by(GapKeyword.search_volume.desc().nullslast()).limit(30).all()
    if gaps:
        ctx["competitor_gaps"] = {"source": "Estimate: DataForSEO Labs",
                                  "rows": [{"keyword": g.keyword, "competitor_position": g.competitor_position,
                                            "volume": g.search_volume, "competitor_url": g.competitor_url} for g in gaps]}
    comps = db.query(Competitor).all()
    if comps:
        ctx["competitors"] = [{"domain": c.domain, "overview_estimate": (c.metrics or {}).get("overview")} for c in comps]
    snap = db.query(BacklinkSnapshot).order_by(BacklinkSnapshot.taken_at.desc()).first()
    if snap:
        ctx["backlinks"] = {"source": "Estimate: DataForSEO Backlinks", "summary": snap.summary}
    props = db.query(ChangeProposal).order_by(ChangeProposal.id.desc()).limit(200).all()
    ctx["approvals"] = {
        "pending": [{"id": p.change_code, "type": p.change_type, "url": p.url, "risk": p.risk_level, "priority": p.priority,
                     "proposed": p.proposed_value[:200]} for p in props if overall_state(p) == "Pending"][:40],
        "implemented_or_verified": [{"id": p.change_code, "type": p.change_type, "url": p.url, "state": overall_state(p),
                                     "verified_at": p.verified_at.isoformat() if p.verified_at else None}
                                    for p in props if overall_state(p) in ("Implemented", "Verified")][:40],
        "failed": [{"id": p.change_code, "url": p.url, "detail": p.verification_detail} for p in props if overall_state(p) == "Failed"][:20]}
    ctx["action_plan_top10"] = [{"task": t.task_code, "priority": t.priority, "problem": t.problem,
                                 "action": t.recommended_action[:300], "basis": t.evidence_basis}
                                for t in db.query(ActionItem).filter(ActionItem.status.in_(("Pending", "In Progress")))
                                .order_by(ActionItem.priority_score.desc()).limit(10)]
    ctx["recent_alerts"] = [{"ts": a.ts.isoformat(), "title": a.title} for a in db.query(Alert).order_by(Alert.ts.desc()).limit(15)]
    rep = db.query(Report).filter_by(status="completed").order_by(Report.generated_at.desc()).first()
    if rep:
        ctx["latest_report"] = {"kind": rep.kind, "period": f"{rep.period_start} to {rep.period_end}",
                                "executive_summary": (rep.data or {}).get("executive_summary"),
                                "kpis": (rep.data or {}).get("kpis")}
        sources.append(f"{rep.kind.title()} report {rep.period_start}–{rep.period_end}")
    return ctx, sources


def new_session(db: Session, user_id: int, title: str = "New conversation") -> ChatSession:
    s = ChatSession(user_id=user_id, title=title[:200])
    db.add(s)
    db.commit()
    return s


def get_session(db: Session, sid: int, user_id: int) -> ChatSession:
    s = db.get(ChatSession, sid)
    if not s or s.user_id != user_id:
        raise NotFound("Conversation not found.")
    return s


def ask(db: Session, session: ChatSession, question: str) -> ChatMessage:
    if not is_connected(db, "claude"):
        raise NotConnected("claude")
    from ..integrations.claude import Claude
    ctx, sources = build_context(db)
    system = (system_base(db) + "\nYou answer questions from Oakcraft's team using the platform data below. "
              + EVIDENCE_RULES + "\nBe specific: name URLs, keywords, change IDs and task IDs. Use short sections and bullet "
              "points. For plans, give week-by-week steps with owners left blank. Remember: website changes only happen "
              "through the Approval Centre.\n\nPLATFORM DATA (JSON, generated " + utcnow().isoformat() + "Z):\n"
              + json.dumps(ctx, default=str, ensure_ascii=False)[:120000])
    history = [{"role": m.role, "content": m.content} for m in session.messages[-16:]]
    db.add(ChatMessage(session_id=session.id, role="user", content=question[:8000]))
    db.commit()
    with Claude(db) as c:
        answer = c.complete(system, history + [{"role": "user", "content": question[:8000]}], max_tokens=4000)
    msg = ChatMessage(session_id=session.id, role="assistant", content=answer, context_sources=sources)
    db.add(msg)
    if session.title == "New conversation":
        session.title = question[:80]
    db.commit()
    return msg


def export_markdown(session: ChatSession) -> str:
    out = [f"# Oakcraft SEO Assistant — {session.title}", f"_Exported {utcnow():%Y-%m-%d %H:%M} UTC_", ""]
    for m in session.messages:
        out.append(f"## {'You' if m.role == 'user' else 'AI assistant'} — {m.created_at:%Y-%m-%d %H:%M}")
        out.append(m.content)
        if m.context_sources:
            out.append(f"\n_Data used: {', '.join(m.context_sources)}_")
        out.append("")
    return "\n".join(out)


def daily_summary(db: Session) -> dict:
    """AI Daily Summary for the dashboard. Falls back to a rule-based summary (clearly labelled) without Claude."""
    ctx, sources = build_context(db)
    if is_connected(db, "claude"):
        from ..integrations.claude import Claude
        prompt = ("Write today's SEO briefing for Oakcraft's owner: 4–6 bullet points — what changed, the biggest "
                  "risk, the biggest opportunity, and the 3 things to do today. " + EVIDENCE_RULES +
                  "\nReturn JSON: {\"headline\": str, \"bullets\": [str]}\nDATA:\n" + json.dumps(ctx, default=str)[:60000])
        with Claude(db) as c:
            out = c.complete_json(system_base(db), prompt, max_tokens=1500)
        out["kind"] = "ai"
    else:
        bullets = []
        if "site_audit" in ctx:
            sa = ctx["site_audit"]
            bullets.append(f"[Verified: site crawl] Health score {sa['overall_score']}/100 across {sa['pages_crawled']} URLs.")
            for i in sa["issues"][:3]:
                bullets.append(f"[Verified: site crawl] {i['issue']} — {i['count']} URL(s), priority {i['priority']}.")
        cmp = ctx.get("search_console_30d_vs_previous", {}).get("gsc")
        if cmp:
            bullets.append(f"[Verified: Search Console] Clicks last 30 days: {cmp['current']['clicks']} "
                           f"({cmp['change_pct']['clicks']}% vs previous 30 days).")
        if ctx["approvals"]["pending"]:
            bullets.append(f"{len(ctx['approvals']['pending'])} change proposal(s) waiting for your approval.")
        if not bullets:
            bullets.append("No data yet — connect Search Console and run the first site scan.")
        out = {"headline": "Daily summary (rule-based — connect Claude for an AI briefing)", "bullets": bullets, "kind": "rule"}
    out["generated_at"] = utcnow().isoformat() + "Z"
    out["sources"] = sources
    row = db.get(ApiCache, "ai:daily_summary")
    if row:
        row.payload, row.fetched_at = out, utcnow()
    else:
        db.add(ApiCache(key="ai:daily_summary", payload=out, fetched_at=utcnow()))
    db.commit()
    return out
