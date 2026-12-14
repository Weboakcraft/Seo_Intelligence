"""Report generation (PDF + XLSX + CSV) with duplicate protection for scheduled runs."""
from __future__ import annotations

import time
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..audit_log import record_error
from ..config import get_settings
from ..errors import Conflict, NotFound
from ..models import Report, utcnow
from . import exports, pdf, report_data


def generate(db: Session, kind: str, *, start: str | None = None, end: str | None = None, by: str = "scheduler",
             scheduled: bool = False, log=print) -> Report:
    s, e = report_data.period_for(kind, start=start, end=end)
    existing = db.query(Report).filter_by(kind=kind, period_start=s, period_end=e).order_by(Report.revision.desc()).first()
    if scheduled and existing and existing.status == "completed":
        log(f"{kind} report for {s}–{e} already exists (#{existing.id}) — not generating a duplicate.")
        return existing
    if existing and existing.status == "running" and (utcnow() - existing.generated_at).total_seconds() < 1800:
        raise Conflict("This report is already being generated.")
    revision = (db.query(func.max(Report.revision)).filter_by(kind=kind, period_start=s, period_end=e).scalar() or 0) + 1
    rep = Report(kind=kind, period_start=s, period_end=e, revision=revision, generated_by=by, status="running")
    db.add(rep)
    db.commit()
    t0 = time.monotonic()
    try:
        data = report_data.build(db, kind, s, e)
        folder = get_settings().data_dir / "reports" / f"{kind}"
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"oakcraft-seo-{kind}-{s}_{e}-r{revision}"
        rep.pdf_path = str(folder / f"{stem}.pdf")
        rep.xlsx_path = str(folder / f"{stem}.xlsx")
        rep.csv_path = str(folder / f"{stem}-csv.zip")
        rep.pages = pdf.render(data, rep.pdf_path)
        exports.to_xlsx(data, rep.xlsx_path)
        exports.to_csv_zip(data, rep.csv_path)
        rep.data = data
        rep.status = "completed"
        rep.generated_at = utcnow()
        db.commit()
        log(f"{kind} report #{rep.id} ({s}–{e}) generated: {rep.pages} pages in {time.monotonic() - t0:.1f}s.")
        return rep
    except Exception as ex:
        db.rollback()
        rep.status = "failed"
        rep.data = {"error": f"{ex.__class__.__name__}: {ex}"}
        db.commit()
        record_error("report", ex)
        raise


def get(db: Session, rid: int) -> Report:
    r = db.get(Report, rid)
    if not r:
        raise NotFound("Report not found.")
    return r


def file_for(rep: Report, fmt: str) -> tuple[Path, str, str]:
    m = {"pdf": (rep.pdf_path, "application/pdf"), "xlsx": (rep.xlsx_path, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
         "csv": (rep.csv_path, "application/zip")}
    if fmt not in m:
        raise NotFound("Unknown format.")
    path, mime = m[fmt]
    if not path or not Path(path).exists():
        raise NotFound("File not found for this report (was it generated successfully?).")
    return Path(path), mime, Path(path).name


def email_report(db: Session, rep: Report, log=print) -> bool:
    from ..integrations.base import is_connected
    from ..integrations.registry import send_email
    from ..settings_store import get_setting
    if not get_setting(db, "report_email_enabled"):
        return False
    if not is_connected(db, "smtp"):
        log("Report email enabled but SMTP not connected — skipped.")
        return False
    to = get_setting(db, "report_email_to")
    path, mime, name = file_for(rep, "pdf")
    summ = "\n".join(f"- {b}" for b in ((rep.data or {}).get("executive_summary") or {}).get("bullets", [])[:7])
    send_email(db, to, f"Oakcraft SEO {rep.kind} report — {rep.period_start} to {rep.period_end}",
               f"The {rep.kind} SEO report for oakcraft.in is attached.\n\n{summ}\n\n— Oakcraft SEO Intelligence AI",
               [(name, path.read_bytes(), mime)])
    log(f"Report #{rep.id} emailed to {to}.")
    return True


def to_dict(r: Report) -> dict:
    return {"id": r.id, "kind": r.kind, "period_start": str(r.period_start), "period_end": str(r.period_end),
            "revision": r.revision, "generated_at": r.generated_at.isoformat() + "Z", "generated_by": r.generated_by,
            "status": r.status, "pages": r.pages, "has_pdf": bool(r.pdf_path), "error": (r.data or {}).get("error")}
