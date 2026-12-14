"""FastAPI application: Oakcraft SEO Intelligence AI (manages https://oakcraft.in/ only)."""
from __future__ import annotations

import logging
import os
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .audit_log import record_error
from .config import get_settings
from .db import SessionLocal, init_db
from .errors import AppError
from .ratelimit import LIMITS, client_ip, limiter

log = logging.getLogger("oakcraft")
VERSION = "1.0.0"


def bootstrap_admin() -> None:
    from .models import User
    from .security import hash_password, validate_password_strength
    s = get_settings()
    db = SessionLocal()
    try:
        if db.query(User).count() == 0 and s.bootstrap_admin_email and s.bootstrap_admin_password:
            validate_password_strength(s.bootstrap_admin_password)
            db.add(User(email=s.bootstrap_admin_email.lower(), name="Administrator", role="admin",
                        password_hash=hash_password(s.bootstrap_admin_password)))
            db.commit()
            log.info("Bootstrap admin created: %s", s.bootstrap_admin_email)
    finally:
        db.close()


def create_app() -> FastAPI:
    s = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if s.sentry_dsn:
        try:
            import sentry_sdk
            sentry_sdk.init(dsn=s.sentry_dsn, traces_sample_rate=0.05, send_default_pii=False)
        except ImportError:
            log.warning("SENTRY_DSN set but sentry-sdk is not installed")
    init_db()
    bootstrap_admin()
    app = FastAPI(title="Oakcraft SEO Intelligence AI", version=VERSION,
                  docs_url=None if s.is_production else "/api/docs", redoc_url=None,
                  openapi_url=None if s.is_production else "/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=s.frontend_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"],
                       max_age=3600)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        rid = uuid.uuid4().hex[:12]
        if request.url.path.startswith("/api/") and request.method != "OPTIONS":
            limit, window = LIMITS["global"]
            ok, retry = limiter.hit(f"global:{client_ip(request)}", limit, window)
            if not ok:
                return JSONResponse({"error": "Too many requests.", "code": "rate_limited"}, status_code=429,
                                    headers={"Retry-After": str(retry)})
            cl = request.headers.get("content-length")
            if cl and cl.isdigit() and int(cl) > 2_000_000:
                return JSONResponse({"error": "Request too large.", "code": "too_large"}, status_code=413)
        t0 = time.monotonic()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if s.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        log.debug("%s %s %s %.0fms", request.method, request.url.path, response.status_code, (time.monotonic() - t0) * 1000)
        return response

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        headers = {"Retry-After": str(exc.detail.get("retry_after"))} if exc.code == "rate_limited" else None
        return JSONResponse({"error": exc.message, "code": exc.code, "detail": exc.detail}, status_code=exc.status_code,
                            headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        msgs = [f"{'.'.join(str(x) for x in e.get('loc', [])[1:])}: {e.get('msg')}" for e in exc.errors()]
        return JSONResponse({"error": "Invalid input — " + "; ".join(msgs)[:500], "code": "invalid_input"}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        record_error(f"api:{request.method} {request.url.path}", exc)
        return JSONResponse({"error": "Unexpected server error. It has been logged.", "code": "server_error"}, status_code=500)

    from .routers import ai, core, research, seo
    for r in (core.router, seo.router, research.router, ai.router):
        app.include_router(r)

    # Optional: serve the built frontend from the same host (otherwise deploy it to GitHub Pages).
    dist = Path(os.getenv("FRONTEND_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"))
    if dist.is_dir() and (dist / "index.html").exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


app = create_app() if os.getenv("OAKCRAFT_NO_APP") != "1" else None
