"""Separate scheduled-job process.

    python -m app.worker

Queues the daily / weekly / monthly jobs at their scheduled times (Asia/Kolkata by default), runs queued jobs
(including 'Scan now' requests from the dashboard) one at a time, and re-queues failed scheduled runs.
Run exactly one worker per deployment (more is safe but unnecessary — queueing is idempotent)."""
from __future__ import annotations

import logging
import signal
import sys

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from .db import SessionLocal, init_db
from .services import automation

log = logging.getLogger("oakcraft.worker")


def _queue(job: str):
    def fn():
        db = SessionLocal()
        try:
            run = automation.queue_job(db, job, trigger="scheduled", requested_by="scheduler")
            log.info("queued %s (%s) status=%s", job, run.period_key, run.status)
        finally:
            db.close()
        automation.run_pending()
    return fn


def _retry():
    db = SessionLocal()
    try:
        n = automation.retry_failed(db)
        if n:
            log.info("re-queued %s failed scheduled run(s)", n)
    finally:
        db.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db()
    db = SessionLocal()
    trig = automation.triggers(db)
    db.close()
    sched = BlockingScheduler(timezone=automation._tz(), job_defaults={"coalesce": True, "max_instances": 1,
                                                                       "misfire_grace_time": 3600})
    for job, t in trig.items():
        sched.add_job(_queue(job), t, id=f"schedule-{job}", replace_existing=True)
    sched.add_job(automation.run_pending, IntervalTrigger(seconds=15), id="run-queue", replace_existing=True)
    sched.add_job(_retry, IntervalTrigger(hours=1), id="retry-failed", replace_existing=True)

    def stop(*_):
        log.info("stopping worker")
        sched.shutdown(wait=False)
        sys.exit(0)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    from datetime import datetime
    now = datetime.now(automation._tz())
    for job, t in trig.items():
        log.info("scheduled %s job — next run %s", job, t.get_next_fire_time(None, now))
    log.info("worker started: polling the job queue every 15 s")
    sched.start()


if __name__ == "__main__":
    main()
