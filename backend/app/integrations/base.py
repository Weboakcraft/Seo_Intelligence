"""Shared plumbing for every external API: credential loading, HTTP with retries,
usage logging and data-sync bookkeeping."""
from __future__ import annotations

import time
from typing import Any, Callable

import httpx
from sqlalchemy.orm import Session

from ..errors import NotConnected, ProviderError
from ..models import ApiUsage, Credential, DataSync, ServiceStatus, utcnow
from ..security import decrypt_json, encrypt_json

# Tests replace this with httpx.MockTransport to exercise parsing without network access.
TRANSPORT_OVERRIDE: httpx.BaseTransport | None = None

PROVIDERS: dict[str, dict[str, Any]] = {
    "google": {
        "label": "Google (Search Console + Analytics 4)",
        "fields": [
            {"name": "service_account_json", "label": "Service account JSON key", "type": "textarea", "secret": True},
        ],
        "help": "Create a service account in Google Cloud, enable the Search Console API and Google Analytics Data API, "
                "add the service-account email as a user on the Search Console property (Restricted is enough) and as a "
                "Viewer on the GA4 property. Then set the GSC property and GA4 property ID in Settings → Site.",
    },
    "pagespeed": {
        "label": "PageSpeed Insights",
        "fields": [{"name": "api_key", "label": "API key (Google Cloud, PageSpeed Insights API enabled)", "type": "password", "secret": True}],
        "help": "An API key raises the free quota. Core Web Vitals field data comes from the Chrome UX Report inside the PSI response.",
    },
    "claude": {
        "label": "Claude API (Anthropic)",
        "fields": [
            {"name": "api_key", "label": "Anthropic API key", "type": "password", "secret": True},
            {"name": "model", "label": "Model", "type": "text", "default": "claude-sonnet-5-5"},
        ],
        "help": "Create a key at console.anthropic.com. The key never leaves the backend.",
    },
    "dataforseo": {
        "label": "DataForSEO (rankings, keyword metrics, competitors, backlinks, Maps)",
        "fields": [
            {"name": "login", "label": "API login", "type": "text"},
            {"name": "password", "label": "API password", "type": "password", "secret": True},
        ],
        "help": "Approved SERP and SEO data provider. Rankings come from its Google SERP API, so Google is never scraped "
                "directly. The Backlinks API needs a separate DataForSEO subscription.",
    },
    "gbp": {
        "label": "Google Business Profile",
        "fields": [
            {"name": "client_id", "label": "OAuth client ID", "type": "text"},
            {"name": "client_secret", "label": "OAuth client secret", "type": "password", "secret": True},
            {"name": "refresh_token", "label": "Refresh token (scope business.manage)", "type": "password", "secret": True},
            {"name": "account_name", "label": "Account resource (accounts/…) — optional", "type": "text"},
            {"name": "location_name", "label": "Location resource (locations/…) — optional", "type": "text"},
        ],
        "help": "Google must approve Business Profile API access for your Cloud project first. Then create OAuth "
                "credentials and a refresh token for the Google account that manages the profile.",
    },
    "shopify": {
        "label": "Shopify Admin API (approval-based publishing)",
        "fields": [
            {"name": "shop_domain", "label": "Shop domain (xxxx.myshopify.com)", "type": "text"},
            {"name": "admin_token", "label": "Admin API access token (shpat_…)", "type": "password", "secret": True},
            {"name": "api_version", "label": "API version", "type": "text", "default": "2026-10"},
        ],
        "help": "Create a custom app in Shopify admin with read_products, read_content and, only if you want "
                "approval-based publishing of SEO titles and meta descriptions, write_products and write_content. "
                "Publishing also requires CMS_PUBLISH_ENABLED=true on the server and an admin approval for each change.",
    },
    "smtp": {
        "label": "Email (SMTP) for report delivery",
        "fields": [
            {"name": "host", "label": "SMTP host", "type": "text"},
            {"name": "port", "label": "Port", "type": "text", "default": "587"},
            {"name": "username", "label": "Username", "type": "text"},
            {"name": "password", "label": "Password / app password", "type": "password", "secret": True},
            {"name": "from_addr", "label": "From address", "type": "text", "default": "marketing@oakcraft.in"},
        ],
        "help": "Optional. Used only to email scheduled PDF reports to the report recipient set in Settings → Site.",
    },
}


# service -> credential provider that holds its secrets
SERVICES: dict[str, str] = {
    "gsc": "google", "ga4": "google", "pagespeed": "pagespeed", "claude": "claude",
    "dataforseo": "dataforseo", "gbp": "gbp", "shopify": "shopify", "smtp": "smtp",
}
SERVICE_LABELS = {
    "gsc": "Google Search Console", "ga4": "Google Analytics 4", "pagespeed": "PageSpeed Insights",
    "claude": "Claude API", "dataforseo": "DataForSEO", "gbp": "Google Business Profile",
    "shopify": "Shopify Admin API", "smtp": "Email (SMTP)",
}
# services that may be tested without saved credentials
KEYLESS_OK = {"pagespeed"}


def _status_row(db: Session, service: str) -> ServiceStatus:
    row = db.get(ServiceStatus, service)
    if row is None:
        row = ServiceStatus(service=service, status="not_configured", message="")
        db.add(row)
        db.flush()
    return row


def save_credentials(db: Session, provider: str, data: dict, by: str) -> Credential:
    if provider not in PROVIDERS:
        raise ProviderError(provider, "Unknown provider")
    existing = db.query(Credential).filter_by(provider=provider).first()
    if existing:
        merged = decrypt_json(existing.data_encrypted)
        for k, v in data.items():
            if v not in (None, "") and not str(v).startswith("••••"):
                merged[k] = v
        existing.data_encrypted = encrypt_json(merged)
        existing.updated_at = utcnow()
        existing.updated_by = by
        cred = existing
    else:
        clean = {k: v for k, v in data.items() if v not in (None, "")}
        cred = Credential(provider=provider, data_encrypted=encrypt_json(clean), updated_by=by)
        db.add(cred)
    for svc, prov in SERVICES.items():
        if prov == provider:
            row = _status_row(db, svc)
            row.status = "configured_untested"
            row.message = "Credentials saved — run the connection test."
    db.commit()
    return cred


def delete_credentials(db: Session, provider: str) -> None:
    db.query(Credential).filter_by(provider=provider).delete()
    for svc, prov in SERVICES.items():
        if prov == provider:
            row = _status_row(db, svc)
            row.status, row.message = "not_configured", "Credentials removed."
    db.commit()


def raw_credentials(db: Session, provider: str) -> dict | None:
    cred = db.query(Credential).filter_by(provider=provider).first()
    if not cred:
        return None
    data = decrypt_json(cred.data_encrypted)
    for f in PROVIDERS[provider]["fields"]:
        if f.get("default") and not data.get(f["name"]):
            data[f["name"]] = f["default"]
    return data


def load_credentials(db: Session, provider: str, *, require_tested: bool = True, service: str | None = None) -> dict:
    service = service or provider
    data = raw_credentials(db, provider)
    if data is None:
        raise NotConnected(service, f"{SERVICE_LABELS.get(service, service)} is not connected. Add credentials in "
                                    f"Settings → Connections and run the connection test.")
    if require_tested and not is_connected(db, service):
        row = db.get(ServiceStatus, service)
        raise NotConnected(service, f"{SERVICE_LABELS.get(service, service)} has not passed its connection test "
                                    f"(status: {row.status if row else 'not_configured'}).")
    return data


def is_connected(db: Session, service: str) -> bool:
    row = db.get(ServiceStatus, service)
    return bool(row and row.status == "connected")


def require_connected(db: Session, service: str) -> None:
    if not is_connected(db, service):
        raise NotConnected(service, f"{SERVICE_LABELS.get(service, service)} is not connected or has not passed "
                                    f"its connection test.")


def set_test_result(db: Session, service: str, ok: bool, message: str) -> None:
    row = _status_row(db, service)
    row.status = "connected" if ok else "failed"
    row.last_test_at = utcnow()
    row.message = message[:2000]
    db.commit()


def service_statuses(db: Session) -> list[dict]:
    from ..models import DataSync
    out = []
    for svc, prov in SERVICES.items():
        row = db.get(ServiceStatus, svc)
        has_creds = db.query(Credential).filter_by(provider=prov).first() is not None
        sync = db.get(DataSync, svc)
        status = row.status if row else ("configured_untested" if has_creds else "not_configured")
        out.append({"service": svc, "label": SERVICE_LABELS[svc], "provider": prov, "status": status,
                    "has_credentials": has_creds, "keyless_ok": svc in KEYLESS_OK,
                    "last_test_at": row.last_test_at.isoformat() + "Z" if row and row.last_test_at else None,
                    "message": row.message if row else "",
                    "last_sync_at": sync.last_success_at.isoformat() + "Z" if sync and sync.last_success_at else None,
                    "last_sync_error": sync.last_error if sync else ""})
    return out


# --------------------------------------------------------------------------- sync bookkeeping
def mark_sync(db: Session, source: str, ok: bool, error: str = "") -> None:
    row = db.get(DataSync, source)
    if row is None:
        row = DataSync(source=source)
        db.add(row)
    row.last_attempt_at = utcnow()
    if ok:
        row.last_success_at = utcnow()
        row.last_error = ""
    else:
        row.last_error = error[:2000]
    db.commit()


# --------------------------------------------------------------------------- HTTP client
class ProviderClient:
    provider = "generic"
    timeout = 60.0
    max_attempts = 3

    def __init__(self, db: Session):
        self.db = db
        self.http = httpx.Client(timeout=self.timeout, transport=TRANSPORT_OVERRIDE,
                                 headers={"User-Agent": "OakcraftSEOIntelligence/1.0"})

    def close(self) -> None:
        self.http.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _log(self, endpoint: str, status: int, ok: bool, ms: int, units: float = 0.0, error: str = "") -> None:
        try:
            self.db.add(ApiUsage(provider=self.provider, endpoint=endpoint[:300], status_code=status, ok=ok,
                                 latency_ms=ms, units=units, error=error[:1000]))
            self.db.commit()
        except Exception:
            self.db.rollback()

    def request(self, method: str, url: str, *, units_fn: Callable[[httpx.Response], float] | None = None,
                endpoint_label: str | None = None, **kw) -> httpx.Response:
        label = endpoint_label or url.split("?")[0]
        last_err = ""
        for attempt in range(1, self.max_attempts + 1):
            t0 = time.monotonic()
            try:
                resp = self.http.request(method, url, **kw)
            except httpx.HTTPError as e:
                ms = int((time.monotonic() - t0) * 1000)
                last_err = f"network error: {e.__class__.__name__}: {e}"
                self._log(label, 0, False, ms, error=last_err)
                if attempt < self.max_attempts:
                    time.sleep(min(2 ** attempt, 8))
                    continue
                raise ProviderError(self.provider, last_err, transient=True)
            ms = int((time.monotonic() - t0) * 1000)
            units = 0.0
            if units_fn and resp.status_code < 400:
                try:
                    units = float(units_fn(resp) or 0)
                except Exception:
                    units = 0.0
            ok = resp.status_code < 400
            self._log(label, resp.status_code, ok, ms, units, "" if ok else resp.text[:500])
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_attempts:
                retry_after = resp.headers.get("retry-after")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else min(2 ** attempt, 8)
                time.sleep(min(wait, 20))
                continue
            if not ok:
                raise ProviderError(self.provider, self._error_text(resp), status=resp.status_code,
                                    transient=resp.status_code in (429, 500, 502, 503, 504))
            return resp
        raise ProviderError(self.provider, last_err or "request failed", transient=True)

    @staticmethod
    def _error_text(resp: httpx.Response) -> str:
        try:
            j = resp.json()
            if isinstance(j, dict):
                err = j.get("error")
                if isinstance(err, dict):
                    return f"HTTP {resp.status_code}: {err.get('message') or err}"
                if err:
                    return f"HTTP {resp.status_code}: {err}"
                if j.get("errors"):
                    return f"HTTP {resp.status_code}: {j['errors']}"
                if j.get("status_message"):
                    return f"HTTP {resp.status_code}: {j['status_message']}"
        except Exception:
            pass
        return f"HTTP {resp.status_code}: {resp.text[:300]}"
