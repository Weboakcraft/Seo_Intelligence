"""Dashboard, alerts, audits & issues, technical SEO centre, approvals, action plan, automation."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..audit_log import record
from ..db import get_db
from ..errors import BadInput, NotFound
from ..models import ActionItem, Alert, AuditRun, ChangeProposal, CrawledPage, Issue, JobRun
from ..ratelimit import client_ip, rate_limit
from ..security import Principal, require
from ..services import actions as act
from ..services import approvals as apv
from ..services import automation, dashboard, fixes
from ..services import issue_catalog as cat
from ..services.audit_engine import PROGRESS, latest_audit, score_band

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------------------------------- dashboard & alerts
@router.get("/dashboard")
def get_dashboard(preset: str = Query("30d", max_length=10), start: str | None = Query(None, max_length=10),
                  end: str | None = Query(None, max_length=10), p: Principal = Depends(require("view")),
                  db: Session = Depends(get_db)):
    return dashboard.build(db, preset, start, end)


@router.get("/alerts")
def alerts(unread: bool = False, limit: int = Query(100, le=500), p: Principal = Depends(require("view")),
           db: Session = Depends(get_db)):
    q = db.query(Alert)
    if unread:
        q = q.filter_by(is_read=False)
    return {"unread": db.query(Alert).filter_by(is_read=False).count(),
            "items": [{"id": a.id, "ts": a.ts.isoformat() + "Z", "kind": a.kind, "severity": a.severity, "title": a.title,
                       "detail": a.detail, "read": a.is_read} for a in q.order_by(Alert.ts.desc()).limit(limit)]}


@router.post("/alerts/read-all")
def alerts_read(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    db.query(Alert).filter_by(is_read=False).update({"is_read": True})
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------------------------------- audits & issues
def _audit_dict(a: AuditRun, full: bool = False) -> dict:
    d = {"id": a.id, "status": a.status, "trigger": a.trigger, "started_at": a.started_at.isoformat() + "Z",
         "finished_at": a.finished_at.isoformat() + "Z" if a.finished_at else None, "pages_crawled": a.pages_crawled,
         "health_score": a.health_score, "technical_score": a.technical_score, "overall_score": a.overall_score,
         "band": score_band(a.overall_score), "error": a.error, "issues_total": (a.summary or {}).get("issues_total"),
         "by_severity": (a.summary or {}).get("by_severity")}
    if full:
        d["summary"] = a.summary
    return d


@router.get("/audits")
def list_audits(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return [_audit_dict(a) for a in db.query(AuditRun).order_by(AuditRun.id.desc()).limit(100)]


@router.get("/audits/latest")
def audit_latest(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    a = latest_audit(db)
    running = db.query(AuditRun).filter_by(status="running").order_by(AuditRun.id.desc()).first()
    out = {"audit": _audit_dict(a, True) if a else None,
           "running": {**_audit_dict(running), "progress": PROGRESS.get(running.id)} if running else None,
           "categories": cat.CATEGORIES}
    if a:
        out["category_counts"] = _category_counts(db, a.id)
    return out


def _category_counts(db: Session, audit_id: int) -> dict:
    rows = db.query(Issue.category, Issue.severity, func.count(Issue.id)).filter_by(audit_id=audit_id) \
        .group_by(Issue.category, Issue.severity).all()
    out: dict = {}
    for c, s, n in rows:
        out.setdefault(c, {"label": cat.CATEGORIES.get(c, c), "critical": 0, "high": 0, "medium": 0, "low": 0})[s] = n
    return out


@router.get("/audits/{aid}")
def audit_detail(aid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    a = db.get(AuditRun, aid)
    if not a:
        raise NotFound("Audit not found.")
    return {**_audit_dict(a, True), "technical": a.technical, "category_counts": _category_counts(db, a.id)}


@router.get("/audits/{aid}/issues")
def audit_issues(aid: int, category: str = Query("", max_length=40), severity: str = Query("", max_length=10),
                 code: str = Query("", max_length=60), q: str = Query("", max_length=200), page: int = Query(1, ge=1),
                 size: int = Query(50, ge=1, le=500), p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    qs = db.query(Issue).filter_by(audit_id=aid)
    if category:
        qs = qs.filter(Issue.category == category)
    if severity:
        qs = qs.filter(Issue.severity == severity)
    if code:
        qs = qs.filter(Issue.code == code)
    if q:
        qs = qs.filter(Issue.url.ilike(f"%{q}%") | Issue.name.ilike(f"%{q}%"))
    total = qs.count()
    from sqlalchemy import case
    rows = qs.order_by(case({"critical": 0, "high": 1, "medium": 2, "low": 3}, value=Issue.severity), Issue.code, Issue.url) \
        .offset((page - 1) * size).limit(size).all()
    props = {pr.id: pr for pr in db.query(ChangeProposal).filter(ChangeProposal.id.in_([r.proposal_id for r in rows if r.proposal_id]))}
    overview = (db.query(Issue.code, Issue.severity, Issue.category, func.count(Issue.id)).filter_by(audit_id=aid)
                .group_by(Issue.code, Issue.severity, Issue.category).all())
    pages = db.query(CrawledPage).filter_by(audit_id=aid).filter(CrawledPage.status_code == 200).count() or 1
    return {"total": total, "page": page, "size": size,
            "items": [_issue_dict(i, props.get(i.proposal_id)) for i in rows],
            "overview": sorted([{"code": c, "name": cat.get(c)["name"], "severity": s, "category": cg,
                                 "category_label": cat.CATEGORIES.get(cg, cg), "count": n,
                                 "share": round(n / pages * 100, 1)} for c, s, cg, n in overview],
                               key=lambda x: (x["category"], ["critical", "high", "medium", "low"].index(x["severity"])))}


def _issue_dict(i: Issue, prop: ChangeProposal | None = None) -> dict:
    c = cat.get(i.code)
    return {"id": i.id, "issue_id": f"ISS-{i.id:06d}", "code": i.code, "name": i.name, "category": i.category,
            "category_label": cat.CATEGORIES.get(i.category, i.category), "severity": i.severity, "priority": i.priority,
            "url": i.url, "description": i.description, "impact": c["impact"], "solution": c["solution"],
            "implementation": c["implementation"], "detail": i.detail, "ai_explanation": i.ai_explanation,
            "can_prepare_fix": True, "proposal": apv.to_dict(prop) if prop else None,
            "approval_status": prop.approval_status if prop else "No proposal yet",
            "verification_status": prop.implementation_status if prop else "—"}


@router.get("/issues/{iid}")
def issue_detail(iid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    i = db.get(Issue, iid)
    if not i:
        raise NotFound("Issue not found.")
    return _issue_dict(i, db.get(ChangeProposal, i.proposal_id) if i.proposal_id else None)


@router.post("/issues/{iid}/explain", dependencies=[Depends(rate_limit("ai"))])
def issue_explain(iid: int, p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    i = db.get(Issue, iid)
    if not i:
        raise NotFound("Issue not found.")
    return {"explanation": fixes.explain_issue(db, i), "label": "AI explanation"}


@router.post("/issues/{iid}/prepare-fix", dependencies=[Depends(rate_limit("ai"))])
def issue_prepare(iid: int, request: Request, image_index: int = 0, p: Principal = Depends(require("manage_seo_data")),
                  db: Session = Depends(get_db)):
    i = db.get(Issue, iid)
    if not i:
        raise NotFound("Issue not found.")
    prop = fixes.prepare_for_issue(db, i, p.email, image_index=image_index)
    i.proposal_id = prop.id
    db.commit()
    record(db, p, "proposal.prepared", prop.change_code, {"issue": i.code, "url": i.url}, ip=client_ip(request))
    return apv.to_dict(prop, True)


@router.get("/audits/{aid}/pages")
def audit_pages(aid: int, q: str = Query("", max_length=200), status: int | None = None, page: int = Query(1, ge=1),
                size: int = Query(50, le=500), p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    qs = db.query(CrawledPage).filter_by(audit_id=aid)
    if q:
        qs = qs.filter(CrawledPage.url.ilike(f"%{q}%") | CrawledPage.title.ilike(f"%{q}%"))
    if status is not None:
        qs = qs.filter(CrawledPage.status_code == status)
    total = qs.count()
    return {"total": total, "items": [{"id": c.id, "url": c.url, "status": c.status_code, "title": c.title,
                                       "meta_description": c.meta_description, "h1": c.h1, "words": c.word_count,
                                       "inlinks": c.inlinks, "depth": c.depth, "indexable": c.indexable,
                                       "in_sitemap": c.in_sitemap, "canonical": c.canonical, "type": c.page_type,
                                       "response_ms": c.response_ms}
                                      for c in qs.order_by(CrawledPage.id).offset((page - 1) * size).limit(size)]}


@router.get("/audits/{aid}/issues.csv")
def audit_issues_csv(aid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Issue ID", "Issue", "Category", "Severity", "Priority", "URL", "Description", "SEO impact", "Recommended fix",
                "Where to fix (Shopify)", "Detail"])
    for i in db.query(Issue).filter_by(audit_id=aid).order_by(Issue.severity, Issue.code):
        c = cat.get(i.code)
        w.writerow([f"ISS-{i.id:06d}", i.name, cat.CATEGORIES[i.category], i.severity, i.priority, i.url, i.description,
                    c["impact"], c["solution"], c["implementation"], str(i.detail)[:1000]])
    return Response("﻿" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="oakcraft-audit-{aid}-issues.csv"'})


@router.get("/technical")
def technical(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    a = latest_audit(db)
    if not a:
        return {"available": False, "reason": "Run a site scan first."}
    hist = db.query(AuditRun).filter_by(status="completed").order_by(AuditRun.id.desc()).limit(30).all()[::-1]
    tech_issues = (db.query(Issue.code, Issue.severity, Issue.category, func.count(Issue.id))
                   .filter(Issue.audit_id == a.id, Issue.category.in_(cat.TECHNICAL_CATEGORIES))
                   .group_by(Issue.code, Issue.severity, Issue.category).all())
    by_run = {}
    for r in hist:
        rows = db.query(Issue.category, func.count(Issue.id)).filter(Issue.audit_id == r.id,
                                                                    Issue.category.in_(cat.TECHNICAL_CATEGORIES)).group_by(Issue.category).all()
        by_run[r.id] = dict(rows)
    return {"available": True, "audit_id": a.id, "finished_at": a.finished_at.isoformat() + "Z",
            "technical_score": a.technical_score, "band": score_band(a.technical_score), "data": a.technical,
            "pagespeed": (a.summary or {}).get("pagespeed"), "url_inspection": (a.summary or {}).get("url_inspection"),
            "issues": [{"code": c, "name": cat.get(c)["name"], "severity": s, "category": cat.CATEGORIES[cg], "count": n,
                        "solution": cat.get(c)["solution"]} for c, s, cg, n in tech_issues],
            "history": [{"id": r.id, "day": r.finished_at.isoformat() + "Z", "technical": r.technical_score,
                         "by_category": {cat.CATEGORIES[k]: v for k, v in by_run[r.id].items()}} for r in hist]}


# ------------------------------------------------------------------------------------------- approvals
@router.get("/approvals")
def list_approvals(state: str = Query("", max_length=30), change_type: str = Query("", max_length=30),
                   risk: str = Query("", max_length=10), q: str = Query("", max_length=200),
                   p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    qs = db.query(ChangeProposal)
    if change_type:
        qs = qs.filter_by(change_type=change_type)
    if risk:
        qs = qs.filter_by(risk_level=risk)
    if q:
        qs = qs.filter(ChangeProposal.url.ilike(f"%{q}%") | ChangeProposal.change_code.ilike(f"%{q}%") |
                       ChangeProposal.proposed_value.ilike(f"%{q}%"))
    items = [apv.to_dict(x) for x in qs.order_by(ChangeProposal.id.desc()).limit(1000)]
    counts: dict = {}
    for x in items:
        counts[x["state"]] = counts.get(x["state"], 0) + 1
    if state:
        items = [x for x in items if x["state"] == state or x["approval_status"] == state]
    return {"items": items, "counts": counts}


class ProposalIn(BaseModel):
    category: str = Field(default="on_page", max_length=40)
    change_type: str = Field(max_length=40)
    url: str = Field(max_length=1000)
    existing_value: str = Field(default="", max_length=50000)
    proposed_value: str = Field(min_length=1, max_length=50000)
    reason: str = Field(min_length=3, max_length=4000)
    seo_benefit: str = Field(default="", max_length=4000)
    priority: Literal["Critical", "High", "Medium", "Low"] = "Medium"
    target_selector: str = Field(default="", max_length=1000)


@router.post("/approvals")
def create_approval(body: ProposalIn, request: Request, p: Principal = Depends(require("manage_seo_data")),
                    db: Session = Depends(get_db)):
    prop = apv.create_proposal(db, **body.model_dump(), source="manual", author="user", created_by=p.email)
    record(db, p, "proposal.created", prop.change_code, {"url": prop.url, "type": prop.change_type}, ip=client_ip(request))
    return apv.to_dict(prop, True)


@router.get("/approvals/{pid}")
def approval_detail(pid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    prop = apv.get_proposal(db, pid)
    return {**apv.to_dict(prop, True), "readiness": apv.implementation_readiness(db, prop),
            "package": apv.implementation_package(prop) if prop.approval_status == "Approved" else None}


class EditIn(BaseModel):
    proposed_value: str = Field(min_length=1, max_length=50000)
    reason: str | None = Field(default=None, max_length=4000)
    note: str = Field(default="", max_length=2000)


@router.patch("/approvals/{pid}")
def edit_approval(pid: int, body: EditIn, request: Request, p: Principal = Depends(require("manage_seo_data")),
                  db: Session = Depends(get_db)):
    prop = apv.edit_proposal(db, apv.get_proposal(db, pid), p.email, proposed_value=body.proposed_value,
                             reason=body.reason, note=body.note)
    record(db, p, "proposal.edited", prop.change_code, {"version": prop.version}, ip=client_ip(request))
    return apv.to_dict(prop, True)


class ApproveIn(BaseModel):
    version: int
    content_hash: str = Field(min_length=64, max_length=64)
    note: str = Field(default="", max_length=2000)


@router.post("/approvals/{pid}/approve")
def approve(pid: int, body: ApproveIn, request: Request, p: Principal = Depends(require("approve_changes")),
            db: Session = Depends(get_db)):
    prop = apv.approve(db, apv.get_proposal(db, pid), p.email, version=body.version, content_hash=body.content_hash,
                       note=body.note)
    record(db, p, "proposal.approved", prop.change_code, {"version": prop.version, "hash": prop.content_hash[:12]},
           ip=client_ip(request))
    return apv.to_dict(prop, True)


class NoteIn(BaseModel):
    note: str = Field(default="", max_length=4000)


@router.post("/approvals/{pid}/reject")
def reject(pid: int, body: NoteIn, request: Request, p: Principal = Depends(require("approve_changes")),
           db: Session = Depends(get_db)):
    prop = apv.reject(db, apv.get_proposal(db, pid), p.email, body.note)
    record(db, p, "proposal.rejected", prop.change_code, {"reason": body.note}, ip=client_ip(request))
    return apv.to_dict(prop, True)


@router.post("/approvals/{pid}/save-for-later")
def save_later(pid: int, body: NoteIn, request: Request, p: Principal = Depends(require("manage_seo_data")),
               db: Session = Depends(get_db)):
    prop = apv.save_for_later(db, apv.get_proposal(db, pid), p.email, body.note)
    record(db, p, "proposal.saved_for_later", prop.change_code, ip=client_ip(request))
    return apv.to_dict(prop, True)


class RevisionIn(BaseModel):
    instructions: str = Field(min_length=3, max_length=4000)


@router.post("/approvals/{pid}/request-revision", dependencies=[Depends(rate_limit("ai"))])
def request_revision(pid: int, body: RevisionIn, request: Request, p: Principal = Depends(require("manage_seo_data")),
                     db: Session = Depends(get_db)):
    prop = apv.request_revision(db, apv.get_proposal(db, pid), p.email, body.instructions)
    record(db, p, "proposal.revision_requested", prop.change_code, {"instructions": body.instructions[:300]},
           ip=client_ip(request))
    return apv.to_dict(prop, True)


class ConfirmIn(BaseModel):
    typed: str = Field(max_length=100)


@router.post("/approvals/{pid}/confirm-high-risk")
def confirm_high_risk(pid: int, body: ConfirmIn, request: Request, p: Principal = Depends(require("approve_changes")),
                      db: Session = Depends(get_db)):
    prop = apv.confirm_high_risk(db, apv.get_proposal(db, pid), p.email, body.typed)
    record(db, p, "proposal.high_risk_confirmed", prop.change_code, ip=client_ip(request))
    return apv.to_dict(prop, True)


@router.post("/approvals/{pid}/implement")
def implement(pid: int, request: Request, p: Principal = Depends(require("approve_changes")), db: Session = Depends(get_db)):
    prop = apv.get_proposal(db, pid)
    res = apv.implement(db, prop, p.email)
    record(db, p, "proposal.implement", prop.change_code, {"mode": res["mode"], "ok": res.get("ok")}, ip=client_ip(request))
    return {"result": res, "proposal": apv.to_dict(prop, True)}


@router.post("/approvals/{pid}/mark-applied")
def mark_applied(pid: int, body: NoteIn, request: Request, p: Principal = Depends(require("approve_changes")),
                 db: Session = Depends(get_db)):
    prop = apv.get_proposal(db, pid)
    res = apv.mark_applied(db, prop, p.email, body.note)
    record(db, p, "proposal.marked_applied", prop.change_code, res, ip=client_ip(request))
    return {"result": res, "proposal": apv.to_dict(prop, True)}


@router.post("/approvals/{pid}/verify", dependencies=[Depends(rate_limit("fetch"))])
def verify(pid: int, request: Request, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    prop = apv.get_proposal(db, pid)
    if prop.implementation_status not in ("Implemented", "Failed", "Manual Action Required", "Verified"):
        raise BadInput("Nothing to verify yet — the change has not been applied.")
    res = apv.verify(db, prop, p.email)
    record(db, p, "proposal.verified", prop.change_code, {"ok": res.get("ok")}, ip=client_ip(request))
    return {"result": res, "proposal": apv.to_dict(prop, True)}


@router.get("/approvals/{pid}/package")
def package(pid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    prop = apv.get_proposal(db, pid)
    if prop.approval_status != "Approved":
        raise BadInput("Implementation packages are only available for approved proposals.")
    return PlainTextResponse(apv.package_markdown(prop), headers={
        "Content-Disposition": f'attachment; filename="{prop.change_code}-v{prop.version}.md"'})


# ------------------------------------------------------------------------------------------- action plan
@router.get("/actions")
def list_actions(status: str = Query("", max_length=20), p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    q = db.query(ActionItem)
    if status:
        q = q.filter_by(status=status)
    return {"items": [act.to_dict(a) for a in q.order_by(ActionItem.priority_score.desc()).limit(1000)],
            "top10": [act.to_dict(a) for a in act.top_today(db)],
            "counts": dict(db.query(ActionItem.status, func.count(ActionItem.id)).group_by(ActionItem.status).all())}


class ActionPatch(BaseModel):
    status: Literal["Pending", "In Progress", "Completed", "Rejected"] | None = None
    assigned_to: str | None = Field(default=None, max_length=255)
    actual_result: str | None = Field(default=None, max_length=4000)
    after_status: str | None = Field(default=None, max_length=4000)


@router.patch("/actions/{aid}")
def patch_action(aid: int, body: ActionPatch, request: Request, p: Principal = Depends(require("manage_seo_data")),
                 db: Session = Depends(get_db)):
    a = act.update(db, aid, **body.model_dump(exclude_none=True))
    record(db, p, "action.updated", a.task_code, body.model_dump(exclude_none=True), ip=client_ip(request))
    return act.to_dict(a)


@router.post("/actions/sync")
def sync_actions(p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    a = latest_audit(db)
    res = act.sync_from_audit(db, a) if a else {}
    res.update(keywords=act.sync_from_keywords(db), gsc=act.sync_from_gsc(db), approvals=act.sync_from_approvals(db))
    return res


# ------------------------------------------------------------------------------------------- automation
@router.get("/automation")
def automation_info(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    runs = db.query(JobRun).order_by(JobRun.id.desc()).limit(50).all()
    return {"schedule": automation.schedule_info(db), "runs": [automation.run_to_dict(r) for r in runs],
            "jobs": {k: {"label": automation.JOB_LABELS[k], "tasks": [n for n, _ in v]} for k, v in automation.JOBS.items()}}


class RunIn(BaseModel):
    job: Literal["audit", "daily", "weekly", "monthly"] = "audit"
    max_pages: int | None = Field(default=None, ge=10, le=5000)


@router.post("/automation/run", dependencies=[Depends(rate_limit("scan"))])
def run_now(body: RunIn, request: Request, p: Principal = Depends(require("run_scans")), db: Session = Depends(get_db)):
    run = automation.queue_job(db, body.job, trigger="manual", requested_by=p.email,
                               params={"max_pages": body.max_pages} if body.max_pages else {})
    record(db, p, "automation.run_now", body.job, {"run_id": run.id}, ip=client_ip(request))
    return automation.run_to_dict(run)


@router.get("/automation/runs/{rid}")
def run_detail(rid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    r = db.get(JobRun, rid)
    if not r:
        raise NotFound("Run not found.")
    d = automation.run_to_dict(r, True, db)
    if r.status == "running":
        running = db.query(AuditRun).filter_by(status="running").order_by(AuditRun.id.desc()).first()
        d["progress"] = PROGRESS.get(running.id) if running else None
    return d
