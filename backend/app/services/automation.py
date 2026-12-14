"""Automation engine: a database-backed job queue run by a separate worker process.

* Scheduled jobs (daily / weekly / monthly) are queued once per period — the unique (job, period) key makes
  duplicate runs and duplicate scheduled reports impossible, even with several workers.
* Only one job runs at a time (overlap protection); stale 'running' jobs are recovered after a crash.
* Each task retries transient failures with back-off; disconnected sources are 'skipped', not failed.
* Automation ONLY analyses and prepares recommendations. It never approves or implements website changes.
"""
from __future__ import annotations

import threading
import time
import traceback
from datetime import datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..audit_log import record_error
from ..config import get_settings
from ..db import SessionLocal
from ..errors import Conflict, NotConnected, ProviderError
from ..models import ChangeProposal, JobLog, JobRun, utcnow
from ..settings_store import get_setting

STALE_AFTER = timedelta(hours=3)
MAX_TASK_ATTEMPTS = 3
MAX_JOB_ATTEMPTS = 3


# ------------------------------------------------------------------------------------------- task functions
def t_audit(db, log, run):
    from .actions import sync_from_audit
    from .audit_engine import run_audit
    a = run_audit(db, trigger=run.trigger, log=log, max_pages=(run.params or {}).get("max_pages"))
    r = sync_from_audit(db, a)
    log(f"Action plan: {r['created']} new task(s), {r['resolved']} verified fixed by this audit.")
    run.params = {**(run.params or {}), "audit_id": a.id}


def t_gsc(db, log, run):
    from .analytics import sync_gsc
    sync_gsc(db, days=480 if (run.params or {}).get("full") else 10, log=log)


def t_ga4(db, log, run):
    from .analytics import sync_ga4
    sync_ga4(db, days=480 if (run.params or {}).get("full") else 10, log=log)


def t_rank_serp(db, log, run):
    from .rankings import track_serp
    log(f"SERP positions stored for {track_serp(db, log=log)} keyword/location/device combinations.")


def t_rank_gsc(db, log, run):
    from ..integrations.base import require_connected
    from .rankings import track_gsc
    require_connected(db, "gsc")
    log(f"GSC positions stored: {track_gsc(db)}.")


def t_keywords_gsc(db, log, run):
    from ..integrations.base import require_connected
    from .keywords import rescore, sync_gsc_positions
    require_connected(db, "gsc")
    log(f"Search Console positions updated for {sync_gsc_positions(db)} keywords.")
    rescore(db)


def t_alerts(db, log, run):
    from ..integrations.base import is_connected
    from .rankings import generate_alerts, newly_indexed_pages
    n = generate_alerts(db)
    if is_connected(db, "gsc"):
        n += newly_indexed_pages(db)
    log(f"{n} new alert(s).")


def t_action_plan(db, log, run):
    from .actions import sync_from_approvals, sync_from_gsc, sync_from_keywords
    log(f"Action plan synced: {sync_from_keywords(db)} keyword, {sync_from_gsc(db)} page and "
        f"{sync_from_approvals(db)} approval reminder task(s).")


def t_prepare_proposals(db, log, run):
    from .audit_engine import latest_audit
    from .fixes import auto_prepare
    a = latest_audit(db)
    if not a:
        log("No audit yet.")
        return
    n = auto_prepare(db, a.id, int(get_setting(db, "auto_prepare_proposals") or 0), log)
    log(f"{n} change proposal(s) prepared — all are waiting for human approval.")


def t_verify_changes(db, log, run):
    from .approvals import verify
    pending = db.query(ChangeProposal).filter(ChangeProposal.implementation_status == "Implemented",
                                              ChangeProposal.change_type != "disavow").all()
    ok = 0
    for p in pending:
        res = verify(db, p, "scheduler")
        ok += bool(res.get("ok"))
    log(f"Re-verified {len(pending)} implemented change(s); {ok} confirmed live.")


def t_daily_summary(db, log, run):
    from .assistant import daily_summary
    s = daily_summary(db)
    log(f"Daily summary generated ({s['kind']}).")


def _report(kind):
    def fn(db, log, run):
        from .reports import email_report, generate
        rep = generate(db, kind, by="scheduler" if run.trigger == "scheduled" else run.requested_by,
                       scheduled=run.trigger == "scheduled", log=log)
        if run.trigger == "scheduled" and kind in ("weekly", "monthly"):
            try:
                email_report(db, rep, log)
            except Exception as e:
                log(f"Report email failed: {e}")
    return fn


def t_competitors(db, log, run):
    from ..integrations.base import require_connected
    from ..models import Competitor
    from .competitors import refresh
    require_connected(db, "dataforseo")
    for c in db.query(Competitor).all():
        try:
            refresh(db, c, log)
        except Exception as e:
            log(f"Competitor {c.domain} failed: {e}")


def t_backlinks(db, log, run):
    from .backlinks import refresh
    refresh(db, log)


def t_keyword_metrics(db, log, run):
    from ..integrations.base import require_connected
    from .keywords import enrich_metrics, rescore
    require_connected(db, "dataforseo")
    log(f"Keyword metrics refreshed for {enrich_metrics(db, log=log)} keyword(s).")
    rescore(db)


def t_local_maps(db, log, run):
    from .local_seo import refresh_maps
    refresh_maps(db, log=log)


def t_gbp(db, log, run):
    from .local_seo import sync_gbp
    sync_gbp(db, log)


def t_backup(db, log, run):
    from .backup import backup_database
    log(backup_database())


JOBS: dict[str, list[tuple[str, Callable]]] = {
    "daily": [("Website health scan", t_audit), ("Search Console sync", t_gsc), ("GA4 sync", t_ga4),
              ("Keyword positions (GSC)", t_keywords_gsc), ("Rank tracking (SERP provider)", t_rank_serp),
              ("Rank tracking (GSC)", t_rank_gsc), ("Ranking & traffic alerts", t_alerts),
              ("Action plan update", t_action_plan), ("Prepare fix proposals (approval required)", t_prepare_proposals),
              ("Verify implemented changes", t_verify_changes), ("AI daily summary", t_daily_summary),
              ("Daily report", _report("daily")), ("Database backup", t_backup)],
    "weekly": [("Competitor analysis", t_competitors), ("Backlink changes", t_backlinks),
               ("Keyword metrics refresh", t_keyword_metrics), ("Local Maps visibility", t_local_maps),
               ("Business Profile sync", t_gbp), ("Weekly report", _report("weekly"))],
    "monthly": [("Full SEO audit", t_audit), ("Search Console full history", t_gsc), ("GA4 full history", t_ga4),
                ("Keyword comparison", t_keyword_metrics), ("Monthly report", _report("monthly")),
                ("Complete SEO audit report", _report("audit"))],
    "audit": [("Website scan", t_audit), ("Prepare fix proposals (approval required)", t_prepare_proposals)],
}
JOB_LABELS = {"daily": "Daily SEO monitoring", "weekly": "Weekly SEO analysis", "monthly": "Monthly SEO audit",
              "audit": "Website scan (Scan now)"}


# ------------------------------------------------------------------------------------------- schedule
def _tz():
    return ZoneInfo(get_settings().timezone)


def triggers(db: Session) -> dict:
    from apscheduler.triggers.cron import CronTrigger
    sch = get_setting(db, "schedule") or {}
    dh, dm = (sch.get("daily") or "06:30").split(":")
    wd, wt = (sch.get("weekly") or "MON 07:00").split()
    wh, wm = wt.split(":")
    md, mt = (sch.get("monthly") or "1 07:30").split()
    mh, mm = mt.split(":")
    tz = _tz()
    return {"daily": CronTrigger(hour=int(dh), minute=int(dm), timezone=tz),
            "weekly": CronTrigger(day_of_week=wd.lower()[:3], hour=int(wh), minute=int(wm), timezone=tz),
            "monthly": CronTrigger(day=int(md), hour=int(mh), minute=int(mm), timezone=tz)}


def period_key(job: str, when: datetime | None = None) -> str:
    d = (when or datetime.now(_tz())).date()
    if job == "daily":
        return f"daily:{d.isoformat()}"
    if job == "weekly":
        y, w, _ = d.isocalendar()
        return f"weekly:{y}-W{w:02d}"
    if job == "monthly":
        return f"monthly:{d:%Y-%m}"
    raise ValueError(job)


def schedule_info(db: Session) -> dict:
    now = datetime.now(_tz())
    out = {}
    for job, trig in triggers(db).items():
        nxt = trig.get_next_fire_time(None, now)
        last_ok = db.query(JobRun).filter_by(job_name=job, status="success").order_by(JobRun.finished_at.desc()).first()
        last = db.query(JobRun).filter_by(job_name=job).order_by(JobRun.id.desc()).first()
        out[job] = {"label": JOB_LABELS[job], "next_run": nxt.isoformat() if nxt else None,
                    "last_success": last_ok.finished_at.isoformat() + "Z" if last_ok and last_ok.finished_at else None,
                    "last_status": last.status if last else None}
    scan = (db.query(JobRun).filter(JobRun.job_name.in_(("audit", "daily", "monthly")), JobRun.status.in_(("success", "partial")))
            .order_by(JobRun.finished_at.desc()).first())
    running = db.query(JobRun).filter(JobRun.status.in_(("running", "queued"))).order_by(JobRun.id).all()
    out["last_successful_scan"] = scan.finished_at.isoformat() + "Z" if scan and scan.finished_at else None
    out["next_scheduled_scan"] = out["daily"]["next_run"]
    out["active"] = [{"id": r.id, "job": r.job_name, "status": r.status} for r in running]
    out["timezone"] = get_settings().timezone
    return out


# ------------------------------------------------------------------------------------------- queue
def queue_job(db: Session, job: str, *, trigger: str = "manual", requested_by: str = "system",
              params: dict | None = None, when: datetime | None = None) -> JobRun:
    if job not in JOBS:
        raise Conflict(f"Unknown job {job}")
    if trigger == "scheduled":
        key = period_key(job, when)
        existing = db.query(JobRun).filter_by(job_name=job, period_key=key).first()
        if existing:
            if existing.status == "failed" and existing.attempts < MAX_JOB_ATTEMPTS:
                existing.status = "queued"
                existing.attempts += 1
                existing.queued_at = utcnow()
                existing.error = ""
                db.commit()
            return existing  # never a duplicate run for the same period
    else:
        active = db.query(JobRun).filter(JobRun.job_name == job, JobRun.status.in_(("queued", "running"))).first()
        if active:
            raise Conflict(f"'{JOB_LABELS[job]}' is already {active.status} (run #{active.id}).")
        key = f"manual:{utcnow():%Y%m%dT%H%M%S%f}"
    run = JobRun(job_name=job, period_key=key, trigger=trigger, status="queued", requested_by=requested_by,
                 params=params or {})
    db.add(run)
    try:
        db.commit()
    except IntegrityError:  # another worker queued the same period at the same moment
        db.rollback()
        return db.query(JobRun).filter_by(job_name=job, period_key=key).first()
    if get_settings().run_jobs_in_api and trigger == "manual":
        threading.Thread(target=run_pending, daemon=True).start()
    return run


def _log(db: Session, run: JobRun, msg: str, level: str = "INFO") -> None:
    db.add(JobLog(run_id=run.id, level=level, message=str(msg)[:4000]))
    run.heartbeat_at = utcnow()
    db.commit()


def recover_stale(db: Session) -> int:
    n = 0
    for r in db.query(JobRun).filter_by(status="running").all():
        if utcnow() - (r.heartbeat_at or r.started_at or r.queued_at) > STALE_AFTER:
            r.status = "failed"
            r.error = "Worker stopped while running (recovered as failed)."
            r.finished_at = utcnow()
            n += 1
    db.commit()
    return n


_run_lock = threading.Lock()


def run_pending(max_jobs: int = 5) -> int:
    """Run queued jobs one at a time. Safe to call from several threads/processes."""
    if not _run_lock.acquire(blocking=False):
        return 0
    done = 0
    try:
        for _ in range(max_jobs):
            db = SessionLocal()
            try:
                recover_stale(db)
                if db.query(JobRun).filter_by(status="running").first():
                    return done  # overlap protection: one job at a time
                run = db.query(JobRun).filter_by(status="queued").order_by(JobRun.queued_at, JobRun.id).first()
                if not run:
                    return done
                # claim atomically
                claimed = (db.query(JobRun).filter(JobRun.id == run.id, JobRun.status == "queued")
                           .update({"status": "running", "started_at": utcnow(), "heartbeat_at": utcnow()}))
                db.commit()
                if not claimed:
                    continue
                db.refresh(run)
                execute(db, run)
                done += 1
            finally:
                db.close()
    finally:
        _run_lock.release()
    return done


def execute(db: Session, run: JobRun) -> JobRun:
    t0 = time.monotonic()
    results = []
    _log(db, run, f"Started {JOB_LABELS[run.job_name]} ({run.trigger}, attempt {run.attempts}).")
    for name, fn in JOBS[run.job_name]:
        res = {"task": name, "status": "ok", "attempts": 0, "error": "", "duration_s": 0}
        ts = time.monotonic()
        for attempt in range(1, MAX_TASK_ATTEMPTS + 1):
            res["attempts"] = attempt
            try:
                fn(db, lambda m, _n=name: _log(db, run, f"[{_n}] {m}"), run)
                res["status"] = "ok"
                break
            except NotConnected as e:
                db.rollback()
                res.update(status="skipped", error=e.message)
                _log(db, run, f"[{name}] skipped — {e.message}", "WARN")
                break
            except Conflict as e:
                db.rollback()
                res.update(status="skipped", error=e.message)
                _log(db, run, f"[{name}] skipped — {e.message}", "WARN")
                break
            except Exception as e:
                db.rollback()
                transient = isinstance(e, ProviderError) and e.transient or isinstance(e, (TimeoutError, ConnectionError))
                res.update(status="failed", error=f"{e.__class__.__name__}: {e}"[:1000])
                _log(db, run, f"[{name}] attempt {attempt} failed: {res['error']}", "ERROR")
                if attempt == 1:
                    record_error(f"job:{run.job_name}:{name}", e)
                if not transient or attempt == MAX_TASK_ATTEMPTS:
                    if not transient:
                        _log(db, run, traceback.format_exc()[-1500:], "DEBUG")
                    break
                time.sleep(min(5 * 2 ** (attempt - 1), 60))
        res["duration_s"] = round(time.monotonic() - ts, 1)
        results.append(res)
        run.tasks = list(results)
        db.commit()
    failed = [r for r in results if r["status"] == "failed"]
    ok = [r for r in results if r["status"] == "ok"]
    run.status = "success" if not failed else ("partial" if ok else "failed")
    run.error = "; ".join(f"{r['task']}: {r['error']}" for r in failed)[:4000]
    run.finished_at = utcnow()
    run.duration_s = round(time.monotonic() - t0, 1)
    run.tasks = results
    db.commit()
    _log(db, run, f"Finished: {run.status} — {len(ok)} ok, {len(failed)} failed, "
                  f"{sum(r['status'] == 'skipped' for r in results)} skipped, {run.duration_s}s.")
    return run


def retry_failed(db: Session) -> int:
    """Hourly: re-queue scheduled runs that failed (up to MAX_JOB_ATTEMPTS)."""
    n = 0
    for r in db.query(JobRun).filter(JobRun.trigger == "scheduled", JobRun.status.in_(("failed", "partial")),
                                     JobRun.attempts < MAX_JOB_ATTEMPTS,
                                     JobRun.finished_at > utcnow() - timedelta(hours=20)).all():
        r.status, r.attempts, r.queued_at = "queued", r.attempts + 1, utcnow()
        n += 1
    db.commit()
    return n


def run_to_dict(r: JobRun, with_logs: bool = False, db: Session | None = None) -> dict:
    d = {"id": r.id, "job": r.job_name, "label": JOB_LABELS.get(r.job_name, r.job_name), "period_key": r.period_key,
         "trigger": r.trigger, "status": r.status, "requested_by": r.requested_by, "attempts": r.attempts,
         "queued_at": r.queued_at.isoformat() + "Z" if r.queued_at else None,
         "started_at": r.started_at.isoformat() + "Z" if r.started_at else None,
         "finished_at": r.finished_at.isoformat() + "Z" if r.finished_at else None, "duration_s": r.duration_s,
         "tasks": r.tasks or [], "error": r.error,
         "tasks_ok": sum(1 for t in r.tasks or [] if t["status"] == "ok"),
         "tasks_failed": sum(1 for t in r.tasks or [] if t["status"] == "failed"),
         "tasks_skipped": sum(1 for t in r.tasks or [] if t["status"] == "skipped")}
    if with_logs and db is not None:
        d["logs"] = [{"ts": l.ts.isoformat() + "Z", "level": l.level, "message": l.message}
                     for l in db.query(JobLog).filter_by(run_id=r.id).order_by(JobLog.id)]
    return d
