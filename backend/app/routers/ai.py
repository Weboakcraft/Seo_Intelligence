"""Content Studio, On-Page Optimizer, AI Assistant, Reports."""
from __future__ import annotations

import json
import threading
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit_log import record
from ..db import SessionLocal, get_db
from ..errors import BadInput, NotFound
from ..integrations.base import is_connected
from ..models import ChatSession, ContentPiece, ContentVersion, OnPageAnalysis, Report
from ..ratelimit import client_ip, rate_limit
from ..security import Principal, require
from ..services import assistant, content, onpage, report_data, reports
from ..services.exports import dataset_csv

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------------------------------- content studio
@router.get("/content")
def list_content(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return {"items": [content.to_dict(c) for c in db.query(ContentPiece).order_by(ContentPiece.id.desc()).limit(300)],
            "types": content.CONTENT_TYPES, "claude_connected": is_connected(db, "claude")}


class GenIn(BaseModel):
    content_type: str = Field(max_length=40)
    topic: str = Field(min_length=3, max_length=300)
    primary_keyword: str = Field(default="", max_length=200)
    secondary: list[str] = Field(default_factory=list, max_length=12)
    audience: str = Field(default="", max_length=300)
    notes: str = Field(default="", max_length=3000)


@router.post("/content/generate", dependencies=[Depends(rate_limit("ai"))])
def generate(body: GenIn, request: Request, p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    piece = content.generate(db, actor=p.email, **body.model_dump())
    record(db, p, "content.generated", piece.topic, {"id": piece.id, "type": piece.content_type}, ip=client_ip(request))
    return content.to_dict(piece, True, db)


class ImproveIn(BaseModel):
    url: str = Field(max_length=1000)
    instructions: str = Field(default="", max_length=3000)


@router.post("/content/improve", dependencies=[Depends(rate_limit("ai"))])
def improve(body: ImproveIn, request: Request, p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    piece = content.improve_existing(db, body.url, body.instructions, p.email)
    record(db, p, "content.improve_existing", body.url, {"id": piece.id}, ip=client_ip(request))
    return content.to_dict(piece, True, db)


@router.get("/content/{cid}")
def get_content(cid: int, version: int | None = None, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    piece = content.get(db, cid)
    d = content.to_dict(piece, True, db)
    if version:
        v = db.query(ContentVersion).filter_by(content_id=cid, version=version).first()
        if not v:
            raise NotFound("Version not found.")
        d["output"], d["warnings"], d["viewing_version"] = v.output, v.warnings, version
    return d


class RewriteIn(BaseModel):
    instructions: str = Field(min_length=3, max_length=3000)


@router.post("/content/{cid}/rewrite", dependencies=[Depends(rate_limit("ai"))])
def rewrite(cid: int, body: RewriteIn, request: Request, p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    piece = content.rewrite(db, content.get(db, cid), body.instructions, p.email)
    record(db, p, "content.rewritten", piece.topic, {"version": piece.current_version}, ip=client_ip(request))
    return content.to_dict(piece, True, db)


class SaveIn(BaseModel):
    output: dict
    note: str = Field(default="", max_length=500)


@router.put("/content/{cid}")
def save_content(cid: int, body: SaveIn, request: Request, p: Principal = Depends(require("manage_seo_data")),
                 db: Session = Depends(get_db)):
    if len(json.dumps(body.output)) > 400_000:
        raise BadInput("Content too large.")
    piece = content.save_edit(db, content.get(db, cid), body.output, p.email, body.note)
    record(db, p, "content.saved", piece.topic, {"version": piece.current_version}, ip=client_ip(request))
    return content.to_dict(piece, True, db)


@router.get("/content/{cid}/compare")
def compare(cid: int, v1: int, v2: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return content.compare(db, content.get(db, cid), v1, v2)


class ReqApprovalIn(BaseModel):
    target_url: str = Field(default="", max_length=1000)


@router.post("/content/{cid}/request-approval")
def request_approval(cid: int, body: ReqApprovalIn, request: Request, p: Principal = Depends(require("manage_seo_data")),
                     db: Session = Depends(get_db)):
    made = content.request_approval(db, content.get(db, cid), p.email, body.target_url)
    record(db, p, "content.approval_requested", str(cid), {"proposals": [m["change_code"] for m in made]}, ip=client_ip(request))
    return {"proposals": made}


@router.get("/content/{cid}/download")
def download_content(cid: int, fmt: Literal["md", "html", "json"] = "md", p: Principal = Depends(require("view")),
                     db: Session = Depends(get_db)):
    piece = content.get(db, cid)
    name = f"oakcraft-content-{cid}-v{piece.current_version}"
    if fmt == "json":
        return Response(json.dumps(piece.output, indent=2, ensure_ascii=False), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{name}.json"'})
    if fmt == "html":
        o = piece.output
        html = (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{o.get('seo_title', '')}</title>"
                f"<meta name='description' content=\"{(o.get('meta_description') or '').replace(chr(34), '&quot;')}\"></head>"
                f"<body><p><em>DRAFT v{piece.current_version} — not published</em></p><h1>{o.get('h1', '')}</h1>"
                f"{o.get('content_html', '')}</body></html>")
        return Response(html, media_type="text/html", headers={"Content-Disposition": f'attachment; filename="{name}.html"'})
    return PlainTextResponse(content.to_markdown(piece), headers={"Content-Disposition": f'attachment; filename="{name}.md"'})


# ------------------------------------------------------------------------------------------- on-page optimizer
class AnalyzeIn(BaseModel):
    url: str = Field(max_length=1000)
    keyword: str = Field(default="", max_length=200)
    use_ai: bool = True


@router.post("/onpage/analyze", dependencies=[Depends(rate_limit("ai"))])
def analyze(body: AnalyzeIn, request: Request, p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    a = onpage.analyse(db, body.url, p.email, body.keyword, body.use_ai)
    record(db, p, "onpage.analyzed", body.url, {"id": a.id, "score": a.score_before}, ip=client_ip(request))
    return onpage.to_dict(a)


@router.get("/onpage")
def onpage_history(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return [{"id": a.id, "url": a.url, "created_at": a.created_at.isoformat() + "Z", "score_before": a.score_before,
             "score_after": (a.after or {}).get("score_after"), "created_by": a.created_by}
            for a in db.query(OnPageAnalysis).order_by(OnPageAnalysis.id.desc()).limit(100)]


@router.get("/onpage/{aid}")
def onpage_detail(aid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return onpage.to_dict(onpage.get(db, aid))


class FieldsIn(BaseModel):
    fields: list[Literal["seo_title", "meta_description", "h1", "content", "schema", "image_alts"]] = Field(min_length=1)


@router.post("/onpage/{aid}/proposals")
def onpage_proposals(aid: int, body: FieldsIn, request: Request, p: Principal = Depends(require("manage_seo_data")),
                     db: Session = Depends(get_db)):
    made = onpage.to_proposals(db, onpage.get(db, aid), body.fields, p.email)
    record(db, p, "onpage.proposals", str(aid), {"proposals": [m["change_code"] for m in made]}, ip=client_ip(request))
    return {"proposals": made}


@router.get("/onpage/{aid}/download")
def onpage_download(aid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    a = onpage.get(db, aid)
    b, af = a.before, a.after or {}
    lines = [f"# On-page optimisation — {a.url}", f"Analysed {a.created_at:%Y-%m-%d %H:%M} UTC · score {a.score_before} → "
             f"{af.get('score_after', 'n/a')} (simulated)", "", "| Element | Before | After (proposed) |", "|---|---|---|",
             f"| SEO title | {b.get('title', '')} | {af.get('seo_title', '')} |",
             f"| Meta description | {b.get('meta_description', '')} | {af.get('meta_description', '')} |",
             f"| H1 | {' / '.join(b.get('h1') or [])} | {af.get('h1', '')} |", "", "## Findings"]
    lines += [f"- {'✅' if f['ok'] else '❌'} {f['check']}" + (f" — {f['fix']}" if f["fix"] else "") for f in a.findings]
    if af.get("recommendations"):
        lines += ["", "## Recommendations"] + [f"- {r}" for r in af["recommendations"]]
    if af.get("suggested_headings"):
        lines += ["", "## Suggested headings"]
        for h in af["suggested_headings"]:
            lines.append(f"- H2: {h.get('h2')}")
            lines += [f"  - H3: {x}" for x in h.get("h3") or []]
    if af.get("content_additions_html"):
        lines += ["", "## Proposed content additions (HTML)", "```html", af["content_additions_html"], "```"]
    lines += ["", "_Proposals only — nothing is changed on oakcraft.in until approved in the Approval Centre._"]
    return PlainTextResponse("\n".join(lines), headers={"Content-Disposition": f'attachment; filename="onpage-{aid}.md"'})


# ------------------------------------------------------------------------------------------- assistant
@router.get("/assistant/sessions")
def sessions(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    if not p.user:
        return {"items": [], "quick_prompts": assistant.QUICK_PROMPTS}
    return {"items": [{"id": s.id, "title": s.title, "created_at": s.created_at.isoformat() + "Z", "messages": len(s.messages)}
                      for s in db.query(ChatSession).filter_by(user_id=p.id).order_by(ChatSession.id.desc()).limit(100)],
            "quick_prompts": assistant.QUICK_PROMPTS, "claude_connected": is_connected(db, "claude")}


@router.post("/assistant/sessions")
def new_session(p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    if not p.user:
        raise BadInput("API tokens cannot hold conversations.")
    s = assistant.new_session(db, p.id)
    return {"id": s.id, "title": s.title}


@router.get("/assistant/sessions/{sid}")
def get_session(sid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    s = assistant.get_session(db, sid, p.id)
    return {"id": s.id, "title": s.title, "messages": [{"id": m.id, "role": m.role, "content": m.content,
                                                         "sources": m.context_sources, "created_at": m.created_at.isoformat() + "Z"}
                                                        for m in s.messages]}


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=8000)


@router.post("/assistant/sessions/{sid}/messages", dependencies=[Depends(rate_limit("ai"))])
def ask(sid: int, body: AskIn, p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    s = assistant.get_session(db, sid, p.id)
    m = assistant.ask(db, s, body.question)
    return {"id": m.id, "role": m.role, "content": m.content, "sources": m.context_sources,
            "created_at": m.created_at.isoformat() + "Z", "title": s.title}


@router.delete("/assistant/sessions/{sid}")
def delete_session(sid: int, p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    db.delete(assistant.get_session(db, sid, p.id))
    db.commit()
    return {"ok": True}


@router.get("/assistant/sessions/{sid}/export")
def export_session(sid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    s = assistant.get_session(db, sid, p.id)
    return PlainTextResponse(assistant.export_markdown(s), headers={"Content-Disposition": f'attachment; filename="oakcraft-ai-analysis-{sid}.md"'})


@router.post("/assistant/daily-summary", dependencies=[Depends(rate_limit("ai"))])
def refresh_summary(p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    return assistant.daily_summary(db)


# ------------------------------------------------------------------------------------------- reports
@router.get("/reports")
def list_reports(kind: str = Query("", max_length=10), p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    q = db.query(Report)
    if kind:
        q = q.filter_by(kind=kind)
    return [reports.to_dict(r) for r in q.order_by(Report.id.desc()).limit(300)]


class ReportIn(BaseModel):
    kind: Literal["daily", "weekly", "monthly", "custom", "audit"]
    start: str | None = Field(default=None, max_length=10)
    end: str | None = Field(default=None, max_length=10)


@router.post("/reports", status_code=202, dependencies=[Depends(rate_limit("scan"))])
def create_report(body: ReportIn, request: Request, p: Principal = Depends(require("generate_reports"))):
    report_data.period_for(body.kind, start=body.start, end=body.end)  # validate before starting

    def work():
        db = SessionLocal()
        try:
            reports.generate(db, body.kind, start=body.start, end=body.end, by=p.email)
        except Exception:
            pass  # stored on the report row and in error events
        finally:
            db.close()
    threading.Thread(target=work, daemon=True).start()
    db = SessionLocal()
    try:
        record(db, p, "report.requested", body.kind, body.model_dump(), ip=client_ip(request))
    finally:
        db.close()
    return {"status": "started", "message": "Report generation started. It appears in the list when ready."}


@router.get("/reports/compare")
def compare_reports(a: int, b: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    ra, rb = reports.get(db, a), reports.get(db, b)
    if ra.generated_at > rb.generated_at:
        ra, rb = rb, ra
    return report_data.compare_reports(ra, rb)


@router.get("/reports/{rid}")
def report_detail(rid: int, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    r = reports.get(db, rid)
    return {**reports.to_dict(r), "data": r.data}


@router.get("/reports/{rid}/download/{fmt}")
def download(rid: int, fmt: Literal["pdf", "xlsx", "csv"], p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    path, mime, name = reports.file_for(reports.get(db, rid), fmt)
    return FileResponse(path, media_type=mime, filename=name)


@router.get("/reports/{rid}/csv/{dataset}")
def report_csv(rid: int, dataset: str, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    r = reports.get(db, rid)
    return Response(dataset_csv(r.data or {}, dataset), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="oakcraft-report-{rid}-{dataset}.csv"'})
