"""Automation: no duplicate scheduled runs, no overlap, retries, skip-when-disconnected, crash recovery."""
from datetime import datetime, timedelta

import pytest

from app.errors import Conflict, ProviderError
from app.models import JobRun, utcnow
from app.services import automation


def test_scheduled_job_is_never_duplicated(db):
    when = datetime(2026, 12, 1, 6, 30, tzinfo=automation._tz())
    a = automation.queue_job(db, "weekly", trigger="scheduled", when=when)
    b = automation.queue_job(db, "weekly", trigger="scheduled", when=when)
    assert a.id == b.id
    assert db.query(JobRun).filter_by(job_name="weekly", period_key=a.period_key).count() == 1
    db.delete(a)
    db.commit()


def test_manual_run_blocked_while_active(db):
    r = automation.queue_job(db, "audit", requested_by="t")
    with pytest.raises(Conflict):
        automation.queue_job(db, "audit", requested_by="t")
    r.status = "skipped"
    db.commit()


def test_task_retry_and_skip_logic(db, monkeypatch):
    calls = {"n": 0}

    def flaky(db_, log, run):
        calls["n"] += 1
        if calls["n"] < 3:
            raise ProviderError("dataforseo", "HTTP 503", status=503, transient=True)
        log("worked on third attempt")

    def disconnected(db_, log, run):
        from app.errors import NotConnected
        raise NotConnected("gsc")

    def broken(db_, log, run):
        raise ValueError("bug")
    monkeypatch.setitem(automation.JOBS, "weekly", [("flaky", flaky), ("needs gsc", disconnected), ("broken", broken)])
    monkeypatch.setattr(automation.time, "sleep", lambda s: None)
    run = JobRun(job_name="weekly", period_key="test:retry", trigger="manual", status="running", started_at=utcnow())
    db.add(run)
    db.commit()
    automation.execute(db, run)
    t = {x["task"]: x for x in run.tasks}
    assert t["flaky"]["status"] == "ok" and t["flaky"]["attempts"] == 3
    assert t["needs gsc"]["status"] == "skipped"
    assert t["broken"]["status"] == "failed" and t["broken"]["attempts"] == 1  # non-transient: no pointless retries
    assert run.status == "partial" and run.duration_s is not None
    d = automation.run_to_dict(run, True, db)
    assert d["tasks_ok"] == 1 and d["tasks_failed"] == 1 and d["tasks_skipped"] == 1 and d["logs"]


def test_stale_running_job_recovered(db):
    r = JobRun(job_name="daily", period_key="test:stale", trigger="scheduled", status="running",
               started_at=utcnow() - timedelta(hours=5), heartbeat_at=utcnow() - timedelta(hours=5))
    db.add(r)
    db.commit()
    assert automation.recover_stale(db) >= 1
    db.refresh(r)
    assert r.status == "failed" and "recovered" in r.error


def test_scan_now_runs_through_queue(client, admin, db):
    r = client.post("/api/automation/run", json={"job": "audit", "max_pages": 20}, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued"
    assert automation.run_pending() == 1
    d = client.get(f"/api/automation/runs/{r.json()['id']}", headers=admin).json()
    assert d["status"] == "success", d
    assert d["tasks"][0]["task"] == "Website scan" and d["tasks"][0]["status"] == "ok"
    info = client.get("/api/automation", headers=admin).json()
    assert info["schedule"]["daily"]["next_run"] and info["schedule"]["last_successful_scan"]


def test_schedule_triggers_use_ist(db):
    trig = automation.triggers(db)
    nxt = trig["daily"].get_next_fire_time(None, datetime.now(automation._tz()))
    assert nxt.tzinfo is not None and (nxt.hour, nxt.minute) == (6, 30)
    assert automation.period_key("weekly", datetime(2026, 12, 14, tzinfo=automation._tz())) == "weekly:2026-W51"
