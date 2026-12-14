"""Real connection tests. A service is marked 'connected' only when its test call succeeds."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from sqlalchemy.orm import Session

from ..errors import AppError, NotConnected
from ..settings_store import site_url
from .base import SERVICES, load_credentials, raw_credentials, set_test_result


def _test_smtp(db: Session) -> str:
    c = load_credentials(db, "smtp", require_tested=False, service="smtp")
    port = int(c.get("port") or 587)
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(c["host"], port, context=ctx, timeout=20) as s:
            s.login(c["username"], c["password"])
    else:
        with smtplib.SMTP(c["host"], port, timeout=20) as s:
            s.starttls(context=ctx)
            s.login(c["username"], c["password"])
    return f"SMTP OK — logged in to {c['host']}:{port} as {c['username']}."


def run_test(db: Session, service: str) -> tuple[bool, str]:
    if service not in SERVICES:
        raise AppError(f"Unknown service {service}")
    provider = SERVICES[service]
    if service != "pagespeed" and raw_credentials(db, provider) is None:
        msg = "No credentials saved."
        set_test_result(db, service, False, msg)
        return False, msg
    try:
        if service == "gsc":
            from .google import SearchConsole
            with SearchConsole(db, require_tested=False) as c:
                msg = c.test()
        elif service == "ga4":
            from .google import Analytics4
            with Analytics4(db, require_tested=False) as c:
                msg = c.test()
        elif service == "pagespeed":
            from .pagespeed import PageSpeed
            with PageSpeed(db) as c:
                msg = c.test(site_url(db))
        elif service == "claude":
            from .claude import Claude
            with Claude(db, require_tested=False) as c:
                msg = c.test()
        elif service == "dataforseo":
            from .dataforseo import DataForSEO
            with DataForSEO(db, require_tested=False) as c:
                msg = c.test()
        elif service == "gbp":
            from .gbp import BusinessProfile
            with BusinessProfile(db, require_tested=False) as c:
                msg = c.test()
        elif service == "shopify":
            from .shopify import Shopify
            with Shopify(db, require_tested=False) as c:
                msg = c.test()
        elif service == "smtp":
            msg = _test_smtp(db)
        else:  # pragma: no cover
            raise AppError("no test")
    except NotConnected as e:
        set_test_result(db, service, False, e.message)
        return False, e.message
    except AppError as e:
        set_test_result(db, service, False, e.message)
        return False, e.message
    except Exception as e:  # unexpected failures must still mark the service as failed
        m = f"{e.__class__.__name__}: {e}"
        set_test_result(db, service, False, m)
        return False, m
    set_test_result(db, service, True, msg)
    return True, msg


def send_email(db: Session, to: str, subject: str, body: str, attachments: list[tuple[str, bytes, str]] | None = None) -> None:
    c = load_credentials(db, "smtp", service="smtp")
    msg = EmailMessage()
    msg["From"] = c.get("from_addr") or c["username"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    for name, data, mime in attachments or []:
        maintype, subtype = mime.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    port = int(c.get("port") or 587)
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(c["host"], port, context=ctx, timeout=30) as s:
            s.login(c["username"], c["password"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(c["host"], port, timeout=30) as s:
            s.starttls(context=ctx)
            s.login(c["username"], c["password"])
            s.send_message(msg)
