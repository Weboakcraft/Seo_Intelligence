"""Test configuration.

Tests run against a local Shopify-style fixture website (tests/fixture_site) and simulated API responses.
Set TEST_DATABASE_URL=postgresql+psycopg://... to run the whole suite on PostgreSQL."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixture_site.server import start_fixture_site  # noqa: E402

FIXTURE_URL, _stop_fixture = start_fixture_site()
DATA_DIR = tempfile.mkdtemp(prefix="oak-test-")
os.environ.update({
    "APP_ENV": "test", "DATA_DIR": DATA_DIR, "ALLOW_PRIVATE_FETCH": "true", "TEST_SITE_URL": FIXTURE_URL,
    "OAKCRAFT_NO_APP": "1", "RUN_JOBS_IN_API": "false", "ADMIN_EMAIL": "admin@oakcraft.in",
    "ADMIN_PASSWORD": "Admin-Pass-2026!", "CRAWL_CONCURRENCY": "3", "FRONTEND_ORIGINS": "http://localhost:5173",
})
if os.getenv("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

ADMIN = ("admin@oakcraft.in", "Admin-Pass-2026!")


@pytest.fixture(scope="session")
def app():
    from app.db import Base, get_engine
    if os.getenv("TEST_DATABASE_URL"):
        from app import models  # noqa: F401
        Base.metadata.drop_all(get_engine())
    from app.main import create_app
    a = create_app()
    yield a
    _stop_fixture()
    shutil.rmtree(DATA_DIR, ignore_errors=True)


@pytest.fixture(scope="session")
def client(app):
    from fastapi.testclient import TestClient
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_limits():
    from app.ratelimit import limiter
    limiter.reset()
    yield


def login(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def admin(client):
    return login(client, *ADMIN)


@pytest.fixture(scope="session")
def users(client, admin):
    out = {}
    for role in ("manager", "analyst", "viewer"):
        email, pw = f"{role}@oakcraft.in", f"{role.title()}-Pass-2026!"
        r = client.post("/api/users", json={"email": email, "password": pw, "role": role, "name": role}, headers=admin)
        assert r.status_code == 200, r.text
        out[role] = login(client, email, pw)
    return out


@pytest.fixture
def db(app):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture(scope="session")
def audit_id(client, app):
    """One real crawl of the fixture site, shared by tests."""
    from app.db import SessionLocal
    from app.services.actions import sync_from_audit
    from app.services.audit_engine import run_audit
    db = SessionLocal()
    a = run_audit(db, trigger="test", log=lambda m: None, max_pages=50)
    sync_from_audit(db, a)
    aid = a.id
    db.close()
    return aid


@pytest.fixture
def mock_http():
    """Install an httpx MockTransport for provider clients; yields a dict of (method, url-substring) -> handler."""
    import httpx
    from app.integrations import base
    routes: list = []

    def handler(request: httpx.Request):
        for method, frag, fn in routes:
            if request.method == method and frag in str(request.url):
                return fn(request)
        return httpx.Response(404, json={"error": {"message": f"no mock for {request.method} {request.url}"}})

    base.TRANSPORT_OVERRIDE = httpx.MockTransport(handler)

    def add(method, frag, fn):
        routes.insert(0, (method, frag, fn))
    yield add
    base.TRANSPORT_OVERRIDE = None
