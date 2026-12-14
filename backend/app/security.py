"""Authentication, role-based access, token handling and secret encryption."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .errors import AppError, Forbidden
from .models import ApiToken, User, utcnow

ROLES = ("admin", "manager", "analyst", "viewer")

# permission -> roles allowed
PERMISSIONS: dict[str, set[str]] = {
    "view": {"admin", "manager", "analyst", "viewer"},
    "run_scans": {"admin", "manager"},
    "manage_seo_data": {"admin", "manager", "analyst"},
    "use_ai": {"admin", "manager", "analyst"},
    "generate_reports": {"admin", "manager", "analyst"},
    "view_system": {"admin", "manager"},
    "manage_settings": {"admin"},
    "manage_users": {"admin"},
    "manage_credentials": {"admin"},
    "approve_changes": {"admin"},  # CMS publishing, disavow approval
}

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
MIN_PASSWORD_LENGTH = 10


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"


# --------------------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], hashed.encode())
    except ValueError:
        return False


def validate_password_strength(password: str) -> None:
    from .errors import BadInput
    if len(password) < MIN_PASSWORD_LENGTH:
        raise BadInput(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    classes = sum([any(c.islower() for c in password), any(c.isupper() for c in password),
                   any(c.isdigit() for c in password), any(not c.isalnum() for c in password)])
    if classes < 3:
        raise BadInput("Password must mix at least three of: lowercase, uppercase, digits, symbols.")


# --------------------------------------------------------------------------- JWT
def create_access_token(user: User) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user.id), "role": user.role, "ver": user.token_version,
               "iat": int(now.timestamp()), "exp": int((now + timedelta(minutes=s.jwt_ttl_minutes)).timestamp()),
               "jti": secrets.token_hex(8)}
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise Unauthorized("Session expired. Please sign in again.")
    except jwt.PyJWTError:
        raise Unauthorized("Invalid session token.")


# --------------------------------------------------------------------------- API tokens
def new_api_token() -> tuple[str, str, str]:
    raw = "oak_" + secrets.token_urlsafe(32)
    return raw, hashlib.sha256(raw.encode()).hexdigest(), raw[:10]


class Principal:
    def __init__(self, user: User | None, role: str, email: str, via: str, token_id: int | None = None):
        self.user = user
        self.role = role
        self.email = email
        self.via = via
        self.token_id = token_id

    @property
    def id(self) -> int | None:
        return self.user.id if self.user else None

    def can(self, permission: str) -> bool:
        return self.role in PERMISSIONS.get(permission, set())


def get_principal(request: Request, authorization: str | None = Header(default=None),
                  db: Session = Depends(get_db)) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized("Sign in required.")
    token = authorization.split(" ", 1)[1].strip()
    if token.startswith("oak_"):
        h = hashlib.sha256(token.encode()).hexdigest()
        t = db.query(ApiToken).filter(ApiToken.token_hash == h, ApiToken.revoked.is_(False)).first()
        if not t:
            raise Unauthorized("Invalid API token.")
        t.last_used = utcnow()
        db.commit()
        p = Principal(None, t.role, f"token:{t.name}", "api_token", t.id)
    else:
        claims = decode_access_token(token)
        user = db.get(User, int(claims["sub"]))
        if not user or not user.is_active or user.token_version != claims.get("ver"):
            raise Unauthorized("Account disabled or session revoked.")
        p = Principal(user, user.role, user.email, "session")
    request.state.principal = p
    return p


def require(permission: str):
    def dep(p: Principal = Depends(get_principal)) -> Principal:
        if not p.can(permission):
            raise Forbidden(f"Your role ({p.role}) does not allow this action ({permission}).")
        return p
    return dep


# --------------------------------------------------------------------------- secret encryption
def _fernet() -> Fernet:
    return Fernet(get_settings().master_key.encode())


def encrypt_json(data: dict) -> str:
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def decrypt_json(token: str) -> dict:
    try:
        return json.loads(_fernet().decrypt(token.encode()).decode())
    except InvalidToken as e:  # wrong MASTER_KEY
        raise AppError("Stored credentials cannot be decrypted. Was MASTER_KEY changed?") from e


SECRET_FIELD_HINTS = ("key", "secret", "password", "token", "json", "private")


def mask_credentials(data: dict) -> dict:
    """Return a view safe for the browser: secrets are replaced by a short mask."""
    out = {}
    for k, v in data.items():
        if any(h in k.lower() for h in SECRET_FIELD_HINTS) and v:
            s = str(v)
            out[k] = f"•••••• ({len(s)} chars)"
        else:
            out[k] = v
    return out
