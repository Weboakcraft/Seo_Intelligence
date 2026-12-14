"""Auth, users, API tokens, settings, connections (incl. Google OAuth), system monitoring, health, Sheets feed."""
from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import timedelta
from typing import Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..audit_log import record
from ..config import get_settings
from ..db import get_db
from ..errors import BadInput, Conflict, NotFound
from ..integrations import base as ib
from ..integrations.registry import run_test
from ..models import (ApiToken, ApiUsage, AuditLog, Credential, ErrorEvent, OAuthState, User, utcnow)
from ..ratelimit import client_ip, rate_limit
from ..security import (LOCKOUT_MINUTES, MAX_FAILED_LOGINS, ROLES, Principal, Unauthorized, create_access_token,
                        decrypt_json, get_principal, hash_password, mask_credentials, new_api_token, require,
                        validate_password_strength, verify_password)
from ..settings_store import DEFAULTS, READ_ONLY, all_settings, set_setting

router = APIRouter(prefix="/api")


def user_dict(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "is_active": u.is_active,
            "last_login": u.last_login.isoformat() + "Z" if u.last_login else None,
            "created_at": u.created_at.isoformat() + "Z"}


# ------------------------------------------------------------------------------------------- auth
class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


@router.post("/auth/login", dependencies=[Depends(rate_limit("login"))])
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    u = db.query(User).filter(func.lower(User.email) == body.email.lower()).first()
    generic = Unauthorized("Email or password is incorrect.")
    if not u or not u.is_active:
        verify_password(body.password, "$2b$12$" + "x" * 53)  # equalise timing
        raise generic
    if u.locked_until and u.locked_until > utcnow():
        raise Unauthorized(f"Account temporarily locked after repeated failed sign-ins. Try again after "
                           f"{u.locked_until:%H:%M} UTC.")
    if not verify_password(body.password, u.password_hash):
        u.failed_logins += 1
        if u.failed_logins >= MAX_FAILED_LOGINS:
            u.locked_until = utcnow() + timedelta(minutes=LOCKOUT_MINUTES)
            u.failed_logins = 0
        db.commit()
        record(db, Principal(u, u.role, u.email, "session"), "auth.login_failed", u.email, ip=client_ip(request))
        raise generic
    u.failed_logins, u.locked_until, u.last_login = 0, None, utcnow()
    db.commit()
    record(db, Principal(u, u.role, u.email, "session"), "auth.login", u.email, ip=client_ip(request))
    return {"token": create_access_token(u), "user": user_dict(u), "expires_in_minutes": get_settings().jwt_ttl_minutes}


@router.get("/auth/me")
def me(p: Principal = Depends(get_principal)):
    from ..security import PERMISSIONS
    return {"user": user_dict(p.user) if p.user else {"email": p.email, "role": p.role},
            "permissions": sorted(k for k, roles in PERMISSIONS.items() if p.role in roles),
            "site": get_settings().default_site_url}


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/auth/change-password")
def change_password(body: PasswordIn, request: Request, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if not p.user or not verify_password(body.current_password, p.user.password_hash):
        raise BadInput("Current password is incorrect.")
    validate_password_strength(body.new_password)
    u = db.get(User, p.user.id)
    u.password_hash = hash_password(body.new_password)
    u.token_version += 1  # sign out other sessions
    db.commit()
    record(db, p, "auth.password_changed", u.email, ip=client_ip(request))
    return {"token": create_access_token(u)}


@router.post("/auth/logout-all")
def logout_all(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if p.user:
        u = db.get(User, p.user.id)
        u.token_version += 1
        db.commit()
        record(db, p, "auth.logout_all", u.email)
    return {"ok": True}


# ------------------------------------------------------------------------------------------- users & tokens
class UserIn(BaseModel):
    email: EmailStr
    name: str = Field(default="", max_length=120)
    role: Literal["admin", "manager", "analyst", "viewer"] = "viewer"
    password: str = Field(min_length=10, max_length=200)


class UserPatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    role: Literal["admin", "manager", "analyst", "viewer"] | None = None
    is_active: bool | None = None


@router.get("/users")
def list_users(p: Principal = Depends(require("manage_users")), db: Session = Depends(get_db)):
    return [user_dict(u) for u in db.query(User).order_by(User.id)]


@router.post("/users")
def create_user(body: UserIn, request: Request, p: Principal = Depends(require("manage_users")), db: Session = Depends(get_db)):
    if db.query(User).filter(func.lower(User.email) == body.email.lower()).first():
        raise Conflict("A user with this email already exists.")
    validate_password_strength(body.password)
    u = User(email=body.email.lower(), name=body.name, role=body.role, password_hash=hash_password(body.password))
    db.add(u)
    db.commit()
    record(db, p, "user.created", u.email, {"role": u.role}, ip=client_ip(request))
    return user_dict(u)


@router.patch("/users/{uid}")
def patch_user(uid: int, body: UserPatch, request: Request, p: Principal = Depends(require("manage_users")),
               db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise NotFound("User not found.")
    if u.id == p.id and (body.role not in (None, "admin") or body.is_active is False):
        raise BadInput("You cannot remove your own admin access.")
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(u, k, v)
    if "role" in changes or changes.get("is_active") is False:
        u.token_version += 1
    db.commit()
    record(db, p, "user.updated", u.email, changes, ip=client_ip(request))
    return user_dict(u)


class ResetIn(BaseModel):
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/users/{uid}/reset-password")
def reset_password(uid: int, body: ResetIn, request: Request, p: Principal = Depends(require("manage_users")),
                   db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise NotFound("User not found.")
    validate_password_strength(body.new_password)
    u.password_hash, u.token_version, u.locked_until = hash_password(body.new_password), u.token_version + 1, None
    db.commit()
    record(db, p, "user.password_reset", u.email, ip=client_ip(request))
    return {"ok": True}


class TokenIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    role: Literal["viewer", "analyst"] = "viewer"


@router.get("/tokens")
def list_tokens(p: Principal = Depends(require("manage_users")), db: Session = Depends(get_db)):
    return [{"id": t.id, "name": t.name, "prefix": t.prefix, "role": t.role, "revoked": t.revoked,
             "created_at": t.created_at.isoformat() + "Z", "last_used": t.last_used.isoformat() + "Z" if t.last_used else None}
            for t in db.query(ApiToken).order_by(ApiToken.id.desc())]


@router.post("/tokens")
def create_token(body: TokenIn, request: Request, p: Principal = Depends(require("manage_users")), db: Session = Depends(get_db)):
    raw, h, prefix = new_api_token()
    db.add(ApiToken(name=body.name, token_hash=h, prefix=prefix, role=body.role, created_by=p.id))
    db.commit()
    record(db, p, "token.created", body.name, {"role": body.role}, ip=client_ip(request))
    return {"token": raw, "note": "Copy this token now — it is shown only once."}


@router.delete("/tokens/{tid}")
def revoke_token(tid: int, request: Request, p: Principal = Depends(require("manage_users")), db: Session = Depends(get_db)):
    t = db.get(ApiToken, tid)
    if not t:
        raise NotFound("Token not found.")
    t.revoked = True
    db.commit()
    record(db, p, "token.revoked", t.name, ip=client_ip(request))
    return {"ok": True}


# ------------------------------------------------------------------------------------------- settings
@router.get("/settings")
def get_all_settings(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    s = get_settings()
    return {"settings": all_settings(db), "read_only": sorted(READ_ONLY),
            "server": {"cms_publish_enabled": s.cms_publish_enabled, "timezone": s.timezone, "env": s.env,
                       "site_url": s.default_site_url, "run_jobs_in_api": s.run_jobs_in_api}}


class SettingIn(BaseModel):
    value: Any


@router.put("/settings/{key}")
def put_setting(key: str, body: SettingIn, request: Request, p: Principal = Depends(require("manage_settings")),
                db: Session = Depends(get_db)):
    v = body.value
    if key in ("gsc_property",) and v and not (str(v).startswith("sc-domain:") or str(v).startswith("https://")):
        raise BadInput("GSC property must look like 'sc-domain:oakcraft.in' or 'https://oakcraft.in/'.")
    if key == "gsc_property" and v and "oakcraft.in" not in str(v) and not get_settings().allow_private_fetch:
        raise BadInput("The Search Console property must belong to oakcraft.in.")
    if key in ("crawl_max_pages",) and not (10 <= int(v) <= 5000):
        raise BadInput("Crawl limit must be between 10 and 5000 pages.")
    if key == "schedule":
        from .. import settings_store  # validate format
        try:
            d, w, m = v["daily"], v["weekly"], v["monthly"]
            assert len(d.split(":")) == 2 and len(w.split()) == 2 and len(m.split()) == 2
        except Exception:
            raise BadInput("Schedule format: {'daily': 'HH:MM', 'weekly': 'MON HH:MM', 'monthly': 'D HH:MM'}")
    set_setting(db, key, v)
    record(db, p, "settings.updated", key, {"value": v if key != "nap" else "updated"}, ip=client_ip(request))
    return {"ok": True}


# ------------------------------------------------------------------------------------------- connections
@router.get("/connections")
def connections(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    providers = {}
    for name, spec in ib.PROVIDERS.items():
        cred = db.query(Credential).filter_by(provider=name).first()
        masked = mask_credentials(decrypt_json(cred.data_encrypted)) if cred and p.can("manage_credentials") else {}
        providers[name] = {**spec, "configured": bool(cred), "values": masked,
                           "updated_at": cred.updated_at.isoformat() + "Z" if cred else None,
                           "updated_by": cred.updated_by if cred else None}
    return {"services": ib.service_statuses(db), "providers": providers,
            "oauth_redirect_uri": get_settings().google_oauth_redirect_uri}


class CredIn(BaseModel):
    values: dict[str, str]


@router.put("/connections/{provider}")
def save_connection(provider: str, body: CredIn, request: Request, p: Principal = Depends(require("manage_credentials")),
                    db: Session = Depends(get_db)):
    if provider not in ib.PROVIDERS:
        raise NotFound("Unknown provider.")
    allowed = {f["name"] for f in ib.PROVIDERS[provider]["fields"]}
    clean = {k: str(v)[:20000] for k, v in body.values.items() if k in allowed}
    if provider == "google" and clean.get("service_account_json"):
        from ..integrations.google import parse_service_account
        parse_service_account(clean["service_account_json"])
    ib.save_credentials(db, provider, clean, p.email)
    record(db, p, "credentials.saved", provider, {"fields": sorted(clean)}, ip=client_ip(request))
    return {"ok": True, "services": ib.service_statuses(db)}


@router.delete("/connections/{provider}")
def delete_connection(provider: str, request: Request, p: Principal = Depends(require("manage_credentials")),
                      db: Session = Depends(get_db)):
    ib.delete_credentials(db, provider)
    record(db, p, "credentials.deleted", provider, ip=client_ip(request))
    return {"ok": True}


@router.post("/connections/{service}/test", dependencies=[Depends(rate_limit("scan"))])
def test_connection(service: str, request: Request, p: Principal = Depends(require("manage_credentials")),
                    db: Session = Depends(get_db)):
    ok, msg = run_test(db, service)
    record(db, p, "connection.tested", service, {"ok": ok, "message": msg[:300]}, ip=client_ip(request))
    return {"ok": ok, "message": msg, "services": ib.service_statuses(db)}


# Google OAuth (authorization-code + PKCE) — used for Business Profile, which does not accept service accounts.
@router.get("/oauth/google/start")
def oauth_start(service: Literal["gbp"] = "gbp", p: Principal = Depends(require("manage_credentials")),
                db: Session = Depends(get_db)):
    s = get_settings()
    if not s.google_oauth_redirect_uri:
        raise BadInput("Set GOOGLE_OAUTH_REDIRECT_URI on the server (e.g. https://api.yourdomain/api/oauth/google/callback).")
    creds = ib.raw_credentials(db, "gbp") or {}
    if not creds.get("client_id") or not creds.get("client_secret"):
        raise BadInput("Save the OAuth client ID and secret for Google Business Profile first.")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(32)
    db.query(OAuthState).filter(OAuthState.created_at < utcnow() - timedelta(minutes=10)).delete()
    db.add(OAuthState(state=state, service=service, code_verifier=verifier, user_id=p.id))
    db.commit()
    q = urlencode({"client_id": creds["client_id"], "redirect_uri": s.google_oauth_redirect_uri, "response_type": "code",
                   "scope": "https://www.googleapis.com/auth/business.manage", "access_type": "offline",
                   "prompt": "consent", "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
    return {"auth_url": f"https://accounts.google.com/o/oauth2/v2/auth?{q}"}


@router.get("/oauth/google/callback")
def oauth_callback(state: str = Query(max_length=200), code: str = Query(default="", max_length=2000),
                   error: str = Query(default="", max_length=200), db: Session = Depends(get_db)):
    s = get_settings()
    st = db.get(OAuthState, state)
    target = f"{s.frontend_url}/#/settings/connections"
    if not st or utcnow() - st.created_at > timedelta(minutes=10):
        return RedirectResponse(f"{target}?oauth=expired")
    db.delete(st)
    db.commit()
    if error or not code:
        return RedirectResponse(f"{target}?oauth=denied")
    import httpx
    creds = ib.raw_credentials(db, "gbp") or {}
    r = httpx.post("https://oauth2.googleapis.com/token", data={
        "code": code, "client_id": creds.get("client_id"), "client_secret": creds.get("client_secret"),
        "redirect_uri": s.google_oauth_redirect_uri, "grant_type": "authorization_code", "code_verifier": st.code_verifier},
        timeout=20)
    if r.status_code != 200 or "refresh_token" not in r.json():
        return RedirectResponse(f"{target}?oauth=failed")
    ib.save_credentials(db, "gbp", {"refresh_token": r.json()["refresh_token"]}, f"oauth:user{st.user_id}")
    ok, _ = run_test(db, "gbp")
    db.add(AuditLog(user_id=st.user_id, user_email="oauth", action="oauth.gbp_connected", target="gbp", detail={"test_ok": ok}))
    db.commit()
    return RedirectResponse(f"{target}?oauth={'ok' if ok else 'saved_test_failed'}")


# ------------------------------------------------------------------------------------------- system
@router.get("/system/audit-logs")
def audit_logs(q: str = Query(default="", max_length=100), limit: int = Query(200, le=1000),
               p: Principal = Depends(require("view_system")), db: Session = Depends(get_db)):
    qs = db.query(AuditLog)
    if q:
        like = f"%{q}%"
        qs = qs.filter((AuditLog.action.ilike(like)) | (AuditLog.user_email.ilike(like)) | (AuditLog.target.ilike(like)))
    return [{"id": a.id, "ts": a.ts.isoformat() + "Z", "user": a.user_email, "action": a.action, "target": a.target,
             "detail": a.detail, "ip": a.ip} for a in qs.order_by(AuditLog.id.desc()).limit(limit)]


@router.get("/system/api-usage")
def api_usage(days: int = Query(30, le=365), p: Principal = Depends(require("view_system")), db: Session = Depends(get_db)):
    since = utcnow() - timedelta(days=days)
    rows = (db.query(ApiUsage.provider, func.count(ApiUsage.id), func.avg(ApiUsage.latency_ms), func.sum(ApiUsage.units))
            .filter(ApiUsage.ts >= since).group_by(ApiUsage.provider).all())
    errors = dict(db.query(ApiUsage.provider, func.count(ApiUsage.id)).filter(ApiUsage.ts >= since, ApiUsage.ok.is_(False))
                  .group_by(ApiUsage.provider).all())
    recent_errors = [{"ts": u.ts.isoformat() + "Z", "provider": u.provider, "endpoint": u.endpoint, "status": u.status_code,
                      "error": u.error[:300]} for u in db.query(ApiUsage).filter(ApiUsage.ok.is_(False))
                     .order_by(ApiUsage.id.desc()).limit(50)]
    return {"days": days, "providers": [{"provider": prov, "calls": n, "errors": errors.get(prov, 0),
                                         "avg_latency_ms": round(lat or 0), "units": round(units or 0, 4)}
                                        for prov, n, lat, units in rows],
            "units_note": "Units: Claude = tokens; DataForSEO = USD cost reported by the API; others = 0.",
            "recent_errors": recent_errors}


@router.get("/system/errors")
def errors(p: Principal = Depends(require("view_system")), db: Session = Depends(get_db)):
    return [{"id": e.id, "ts": e.ts.isoformat() + "Z", "source": e.source, "message": e.message, "detail": e.detail[-2000:]}
            for e in db.query(ErrorEvent).order_by(ErrorEvent.id.desc()).limit(200)]


@router.get("/system/backups")
def backups(p: Principal = Depends(require("view_system"))):
    from ..services.backup import list_backups
    return list_backups()


@router.post("/system/backups")
def run_backup(request: Request, p: Principal = Depends(require("manage_settings")), db: Session = Depends(get_db)):
    from ..services.backup import backup_database
    msg = backup_database()
    record(db, p, "system.backup", "", {"result": msg}, ip=client_ip(request))
    return {"message": msg}


@router.get("/health")
def health(db: Session = Depends(get_db)):
    from sqlalchemy import text
    db.execute(text("SELECT 1"))
    return {"status": "ok", "site": get_settings().default_site_url, "time": utcnow().isoformat() + "Z"}


# ------------------------------------------------------------------------------------------- Google Sheets mirror feed
@router.get("/export/sheet-feed")
def sheet_feed(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    """Read-only feed for the Google Apps Script mirror (use a viewer API token)."""
    from ..models import ActionItem, AuditRun, ChangeProposal, Keyword
    from ..services.approvals import overall_state
    from ..services.audit_engine import latest_audit
    a = latest_audit(db)
    return {
        "generated_at": utcnow().isoformat() + "Z",
        "audit": {"id": a.id, "finished_at": a.finished_at.isoformat() + "Z", "overall": a.overall_score,
                  "technical": a.technical_score, "pages": a.pages_crawled, "by_severity": (a.summary or {}).get("by_severity")} if a else None,
        "audit_history": [{"id": r.id, "finished_at": r.finished_at.isoformat() + "Z", "overall": r.overall_score,
                           "technical": r.technical_score} for r in db.query(AuditRun).filter_by(status="completed")
                          .order_by(AuditRun.id.desc()).limit(60)],
        "keywords": [{"keyword": k.keyword, "volume_estimate": k.search_volume, "difficulty_estimate": k.keyword_difficulty,
                      "gsc_position": k.gsc_position, "serp_position": k.serp_position, "opportunity": k.opportunity_score,
                      "tracked": k.is_tracked, "target_url": k.target_url} for k in db.query(Keyword).limit(2000)],
        "actions": [{"task": t.task_code, "priority": t.priority, "status": t.status, "category": t.category,
                     "problem": t.problem, "action": t.recommended_action[:500]} for t in db.query(ActionItem).limit(1000)],
        "approvals": [{"id": c.change_code, "type": c.change_type, "url": c.url, "state": overall_state(c),
                       "approval": c.approval_status, "implementation": c.implementation_status, "risk": c.risk_level,
                       "created": c.created_at.isoformat() + "Z"} for c in db.query(ChangeProposal).limit(2000)],
    }
