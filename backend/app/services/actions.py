"""SEO Action Plan: every recommendation becomes a trackable task; the top 10 are picked daily.
Tasks for audit issues are auto-checked against the next audit (before/after)."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy.orm import Session

from ..errors import BadInput, NotFound
from ..models import ActionItem, AuditRun, ChangeProposal, Issue, Keyword, utcnow
from . import issue_catalog as cat

STATUSES = ("Pending", "In Progress", "Completed", "Rejected")
P_SCORE = {"P1": 100, "P2": 70, "P3": 40, "P4": 15}


def _upsert(db: Session, key: str, **fields) -> ActionItem:
    reopen = fields.pop("_reopen", False)
    a = db.query(ActionItem).filter_by(dedupe_key=key).first()
    if a is None:
        a = ActionItem(dedupe_key=key, task_code="TMP", **fields)
        db.add(a)
        db.flush()
        a.task_code = f"SEO-{a.id:05d}"
    else:
        for k in ("problem", "recommended_action", "priority", "priority_score", "expected_benefit", "urls"):
            if k in fields:
                setattr(a, k, fields[k])
        if a.status == "Completed" and reopen and a.actual_result.startswith("Verified fixed"):
            a.status = "Pending"
            a.completed_at = None
            a.actual_result = (a.actual_result + " | " if a.actual_result else "") + "Re-opened: issue found again in a later audit."
    a.last_seen_at = utcnow()
    return a


def sync_from_audit(db: Session, audit: AuditRun) -> dict:
    by_code: dict[str, list[Issue]] = defaultdict(list)
    for i in db.query(Issue).filter_by(audit_id=audit.id):
        by_code[i.code].append(i)
    html_pages = max((audit.summary or {}).get("html_pages", 1), 1)
    created = 0
    for code, items in by_code.items():
        c = cat.get(code)
        n = len({i.url for i in items})
        prio = cat.priority_for(c["severity"], 1.0 if c["site_level"] else n / html_pages)
        key = f"audit:{code}"
        exists = db.query(ActionItem).filter_by(dedupe_key=key).first()
        a = _upsert(db, key, category=cat.CATEGORIES[c["category"]], source="audit", source_ref=code,
                    problem=f"{c['name']} — {n} URL(s) affected (audit #{audit.id}).",
                    recommended_action=f"{c['solution']} {c['implementation']}", priority=prio,
                    priority_score=P_SCORE[prio] + min(n, 50) * 0.4, expected_benefit=c["impact"],
                    urls=sorted({i.url for i in items})[:50], evidence_basis="verified", _reopen=True)
        if not exists:
            a.before_status = f"{n} URL(s) affected in audit #{audit.id}"
            created += 1
        a.after_status = f"{n} URL(s) still affected in audit #{audit.id}"
    # tasks whose issue disappeared → verified fixed by this audit
    resolved = 0
    for a in db.query(ActionItem).filter(ActionItem.source == "audit", ActionItem.status.in_(("Pending", "In Progress"))):
        if a.source_ref not in by_code:
            a.after_status = f"0 URLs affected in audit #{audit.id}"
            a.actual_result = f"Verified fixed by audit #{audit.id} on {audit.finished_at:%Y-%m-%d}."
            a.status = "Completed"
            a.completed_at = utcnow()
            resolved += 1
    db.commit()
    return {"created": created, "resolved": resolved}


def sync_from_keywords(db: Session) -> int:
    n = 0
    for kw in db.query(Keyword).filter(Keyword.opportunity_score >= 70).order_by(Keyword.opportunity_score.desc()).limit(25):
        basis = "verified" if kw.gsc_position else "estimate"
        _upsert(db, f"kw:{kw.keyword}", category="Keywords", source="keywords", source_ref=kw.keyword,
                problem=f"High-opportunity keyword '{kw.keyword}' (score {kw.opportunity_score}"
                        + (f", GSC position {kw.gsc_position}" if kw.gsc_position else "") + ").",
                recommended_action=kw.recommended_action, priority="P2" if kw.opportunity_score >= 80 else "P3",
                priority_score=kw.opportunity_score * 0.8, expected_benefit="More qualified organic visits for a buyer query.",
                urls=[kw.target_url] if kw.target_url else [], evidence_basis=basis,
                before_status=f"GSC position {kw.gsc_position}" if kw.gsc_position else "Not ranking / no GSC data")
        n += 1
    db.commit()
    return n


def sync_from_gsc(db: Session) -> int:
    from .analytics import pages_performance, resolve_range
    try:
        perf = pages_performance(db, resolve_range("30d"))
    except Exception:
        return 0
    n = 0
    for r in perf["underperforming"][:15]:
        _upsert(db, f"gsc:page:{r['page']}", category="Search performance", source="gsc", source_ref=r["page"],
                problem=f"Underperforming page: {'; '.join(r['reasons'])}.",
                recommended_action="Run the On-Page Optimizer for this URL and review the title/meta proposals.",
                priority="P2", priority_score=60 + min(r["impressions"] / 100, 30),
                expected_benefit="More clicks from impressions the page already gets.", urls=[r["page"]],
                evidence_basis="verified", before_status=f"{r['clicks']} clicks, {r['impressions']} impressions, "
                                                         f"CTR {r['ctr']*100:.1f}%, pos {r['position']:.1f} (30 days)")
        n += 1
    db.commit()
    return n


def sync_from_approvals(db: Session) -> int:
    old = utcnow() - timedelta(days=7)
    stale = db.query(ChangeProposal).filter(ChangeProposal.approval_status.in_(("Pending", "Revision Requested")),
                                            ChangeProposal.created_at < old).count()
    if stale:
        _upsert(db, "approvals:stale", category="Approvals", source="approvals", source_ref="stale",
                problem=f"{stale} change proposal(s) waiting for review for more than 7 days.",
                recommended_action="Review the Approval Centre: approve, edit, reject or save for later.",
                priority="P2", priority_score=65, expected_benefit="Fixes only reach the site after approval.",
                evidence_basis="verified")
        db.commit()
    return stale


def top_today(db: Session, n: int = 10) -> list[ActionItem]:
    return (db.query(ActionItem).filter(ActionItem.status.in_(("Pending", "In Progress")))
            .order_by(ActionItem.priority_score.desc(), ActionItem.id).limit(n).all())


def update(db: Session, aid: int, *, status: str | None = None, assigned_to: str | None = None,
           actual_result: str | None = None, after_status: str | None = None) -> ActionItem:
    a = db.get(ActionItem, aid)
    if not a:
        raise NotFound("Task not found.")
    if status:
        if status not in STATUSES:
            raise BadInput(f"Status must be one of {STATUSES}")
        a.status = status
        a.completed_at = utcnow() if status == "Completed" else None
    if assigned_to is not None:
        a.assigned_to = assigned_to[:255]
    if actual_result is not None:
        a.actual_result = actual_result[:4000]
    if after_status is not None:
        a.after_status = after_status[:4000]
    db.commit()
    return a


def to_dict(a: ActionItem) -> dict:
    d = {c: getattr(a, c) for c in ("id", "task_code", "category", "problem", "recommended_action", "priority",
                                    "priority_score", "status", "assigned_to", "before_status", "after_status",
                                    "expected_benefit", "actual_result", "source", "source_ref", "urls", "evidence_basis")}
    d["created_at"] = a.created_at.isoformat() + "Z"
    d["completed_at"] = a.completed_at.isoformat() + "Z" if a.completed_at else None
    return d
