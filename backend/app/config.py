"""Application settings, read from environment variables.

Secrets (JWT_SECRET, MASTER_KEY) must be supplied by the hosting environment in
production. In development they are generated once and kept in DATA_DIR/.dev_secrets
(never commit that file).
"""
from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.fernet import Fernet

# The platform manages exactly one website. This is a fixed project setting, not user-editable.
OAKCRAFT_SITE_URL = "https://oakcraft.in/"
OAKCRAFT_DOMAIN = "oakcraft.in"


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _list(name: str, default: str = "") -> list[str]:
    raw = os.getenv(name, default)
    return [x.strip().rstrip("/") for x in raw.split(",") if x.strip()]


@dataclass
class Settings:
    app_name: str = "Oakcraft SEO Intelligence AI"
    env: str = field(default_factory=lambda: os.getenv("APP_ENV", "development"))
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", Path(__file__).resolve().parent.parent / "data")))
    database_url: str = ""
    jwt_secret: str = ""
    master_key: str = ""
    jwt_ttl_minutes: int = field(default_factory=lambda: _int("JWT_TTL_MINUTES", 480))
    frontend_origins: list[str] = field(default_factory=lambda: _list("FRONTEND_ORIGINS", "http://localhost:8080,http://127.0.0.1:8080"))
    scheduler_enabled: bool = field(default_factory=lambda: _bool("SCHEDULER_ENABLED", True))
    timezone: str = field(default_factory=lambda: os.getenv("APP_TIMEZONE", "Asia/Kolkata"))
    # Safety: CMS publishing is OFF unless explicitly enabled; every change still needs admin approval.
    cms_publish_enabled: bool = field(default_factory=lambda: _bool("CMS_PUBLISH_ENABLED", False))
    # Only for automated tests against a local fixture site. Never enable in production.
    allow_private_fetch: bool = field(default_factory=lambda: _bool("ALLOW_PRIVATE_FETCH", False))
    default_site_url: str = OAKCRAFT_SITE_URL
    crawl_max_pages: int = field(default_factory=lambda: _int("CRAWL_MAX_PAGES", 500))
    crawl_concurrency: int = field(default_factory=lambda: _int("CRAWL_CONCURRENCY", 4))
    user_agent: str = field(default_factory=lambda: os.getenv(
        "CRAWLER_USER_AGENT", "OakcraftSEOBot/1.0 (+https://oakcraft.in/; site audit)"))
    report_email_to: str = field(default_factory=lambda: os.getenv("REPORT_EMAIL_TO", "marketing@oakcraft.in"))
    backup_retention_days: int = field(default_factory=lambda: _int("BACKUP_RETENTION_DAYS", 14))
    sentry_dsn: str = field(default_factory=lambda: os.getenv("SENTRY_DSN", ""))
    bootstrap_admin_email: str = field(default_factory=lambda: os.getenv("ADMIN_EMAIL", ""))
    bootstrap_admin_password: str = field(default_factory=lambda: os.getenv("ADMIN_PASSWORD", ""))
    frontend_url: str = field(default_factory=lambda: os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/"))
    google_oauth_redirect_uri: str = field(default_factory=lambda: os.getenv("GOOGLE_OAUTH_REDIRECT_URI", ""))
    # In production the API only queues jobs; the separate worker process runs them.
    run_jobs_in_api: bool = field(default_factory=lambda: _bool("RUN_JOBS_IN_API", False))

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "reports").mkdir(exist_ok=True)
        (self.data_dir / "backups").mkdir(exist_ok=True)
        self.database_url = os.getenv("DATABASE_URL", f"sqlite:///{self.data_dir / 'oakcraft_seo.db'}")
        # Test-only override so the automated suite can crawl a local copy of a Shopify-style site.
        test_site = os.getenv("TEST_SITE_URL", "")
        if test_site:
            if self.is_production or not self.allow_private_fetch:
                raise RuntimeError("TEST_SITE_URL is only allowed in test mode (ALLOW_PRIVATE_FETCH=true, non-production)")
            self.default_site_url = test_site if test_site.endswith("/") else test_site + "/"
        self.jwt_secret = os.getenv("JWT_SECRET", "")
        self.master_key = os.getenv("MASTER_KEY", "")
        if self.is_production:
            missing = [n for n, v in (("JWT_SECRET", self.jwt_secret), ("MASTER_KEY", self.master_key)) if not v]
            if missing:
                raise RuntimeError(f"Missing required secrets in production: {', '.join(missing)}")
            if self.allow_private_fetch:
                raise RuntimeError("ALLOW_PRIVATE_FETCH must not be enabled in production")
        else:
            self._load_dev_secrets()
        Fernet(self.master_key.encode())  # validates key format early

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"

    def _load_dev_secrets(self) -> None:
        path = self.data_dir / ".dev_secrets"
        stored = {}
        if path.exists():
            stored = json.loads(path.read_text())
        changed = False
        if not self.jwt_secret:
            if "JWT_SECRET" not in stored:
                stored["JWT_SECRET"] = secrets.token_urlsafe(48)
                changed = True
            self.jwt_secret = stored["JWT_SECRET"]
        if not self.master_key:
            if "MASTER_KEY" not in stored:
                stored["MASTER_KEY"] = Fernet.generate_key().decode()
                changed = True
            self.master_key = stored["MASTER_KEY"]
        if changed:
            path.write_text(json.dumps(stored))
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> None:
    """Used by tests after changing environment variables."""
    global _settings
    _settings = None
