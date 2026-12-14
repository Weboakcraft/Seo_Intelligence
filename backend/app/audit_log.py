from __future__ import annotations

import logging
import traceback

from sqlalchemy.orm import Session

from .models import AuditLog, ErrorEvent

log = logging.getLogger("oakcraft")


def record(db: Session, principal, action: str, target: str = "", detail: dict | None = None, ip: str = "") -> None:
    db.add(AuditLog(user_id=getattr(principal, "id", None), user_email=getattr(principal, "email", "system"),
                    action=action, target=str(target)[:500], detail=detail or {}, ip=ip))
    db.commit()


def record_system(action: str, target: str = "", detail: dict | None = None) -> None:
    from .db import SessionLocal
    db = SessionLocal()
    try:
        db.add(AuditLog(user_email="system", action=action, target=str(target)[:500], detail=detail or {}))
        db.commit()
    finally:
        db.close()


def record_error(source: str, exc: BaseException | str) -> None:
    from .db import SessionLocal
    msg = str(exc)
    tb = traceback.format_exc() if isinstance(exc, BaseException) else ""
    log.error("%s: %s", source, msg)
    try:
        db = SessionLocal()
        db.add(ErrorEvent(source=source[:80], message=msg[:2000], detail=tb[-6000:]))
        db.commit()
        db.close()
    except Exception:  # never let error recording crash the caller
        log.exception("could not store error event")
