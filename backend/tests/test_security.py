import time

import pytest

from tests.conftest import ADMIN, login


def test_password_hashing_and_strength():
    from app.errors import BadInput
    from app.security import hash_password, validate_password_strength, verify_password
    h = hash_password("Correct-Horse-9")
    assert verify_password("Correct-Horse-9", h)
    assert not verify_password("wrong", h)
    with pytest.raises(BadInput):
        validate_password_strength("short")
    with pytest.raises(BadInput):
        validate_password_strength("alllowercaseletters")


def test_secret_encryption_roundtrip_and_masking():
    from app.security import decrypt_json, encrypt_json, mask_credentials
    tok = encrypt_json({"api_key": "sk-ant-secret", "model": "x"})
    assert "sk-ant-secret" not in tok
    assert decrypt_json(tok)["api_key"] == "sk-ant-secret"
    m = mask_credentials({"api_key": "sk-ant-secret", "login": "me", "password": "p4ss"})
    assert "secret" not in str(m) and m["login"] == "me" and "p4ss" not in str(m)


def test_ssrf_guard_blocks_private_addresses(app):
    from app.config import get_settings
    from app.errors import BadInput
    from app.netguard import validate_public_url
    s = get_settings()
    s.allow_private_fetch = False
    try:
        for u in ("http://127.0.0.1/", "http://10.0.0.5/x", "http://169.254.169.254/latest/meta-data", "ftp://oakcraft.in/",
                  "http://user:pw@oakcraft.in/"):
            with pytest.raises(BadInput):
                validate_public_url(u)
    finally:
        s.allow_private_fetch = True


def test_rate_limiter():
    from app.ratelimit import SlidingWindowLimiter
    l = SlidingWindowLimiter()
    assert all(l.hit("k", 3, 60)[0] for _ in range(3))
    ok, retry = l.hit("k", 3, 60)
    assert not ok and retry > 0


def test_requires_auth_and_security_headers(client):
    r = client.get("/api/dashboard")
    assert r.status_code == 401
    r = client.get("/api/health")
    assert r.status_code == 200
    for h in ("x-content-type-options", "x-frame-options", "referrer-policy", "x-request-id"):
        assert h in r.headers
    assert r.headers["cache-control"] == "no-store"


def test_login_lockout(client, admin):
    client.post("/api/users", json={"email": "lock@oakcraft.in", "password": "Lock-Pass-2026!", "role": "viewer"}, headers=admin)
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": "lock@oakcraft.in", "password": "bad"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": "lock@oakcraft.in", "password": "Lock-Pass-2026!"})
    assert r.status_code == 401 and "locked" in r.json()["error"]


def test_login_rate_limit(client):
    codes = [client.post("/api/auth/login", json={"email": "nobody@oakcraft.in", "password": "x"}).status_code for _ in range(12)]
    assert 429 in codes


def test_role_permissions(client, admin, users):
    v, a, m = users["viewer"], users["analyst"], users["manager"]
    assert client.get("/api/dashboard", headers=v).status_code == 200
    assert client.put("/api/settings/thin_content_words", json={"value": 300}, headers=v).status_code == 403
    assert client.put("/api/settings/thin_content_words", json={"value": 300}, headers=m).status_code == 403
    assert client.put("/api/settings/thin_content_words", json={"value": 300}, headers=admin).status_code == 200
    assert client.post("/api/keywords", json={"keyword": "x chair"}, headers=v).status_code == 403
    assert client.post("/api/automation/run", json={"job": "audit"}, headers=a).status_code == 403
    assert client.get("/api/users", headers=m).status_code == 403
    assert client.put("/api/connections/claude", json={"values": {"api_key": "x"}}, headers=m).status_code == 403
    assert client.get("/api/system/audit-logs", headers=v).status_code == 403


def test_single_website_is_fixed(client, admin):
    r = client.put("/api/settings/site_url", json={"value": "https://other-site.com/"}, headers=admin)
    assert r.status_code == 403
    r = client.post("/api/onpage/analyze", json={"url": "https://www.example.com/page"}, headers=admin)
    assert r.status_code == 422 and "manages only" in r.json()["error"]
    r = client.post("/api/competitors", json={"domain": "127.0.0.1"}, headers=admin)
    assert r.status_code == 422


def test_credentials_never_returned_in_plain(client, admin):
    r = client.put("/api/connections/claude", json={"values": {"api_key": "sk-ant-SUPERSECRET-123", "model": "claude-sonnet-5-5"}},
                   headers=admin)
    assert r.status_code == 200
    body = client.get("/api/connections", headers=admin).text
    assert "SUPERSECRET" not in body
    svc = {s["service"]: s for s in client.get("/api/connections", headers=admin).json()["services"]}
    assert svc["claude"]["status"] == "configured_untested"  # never 'connected' without a passing test
    client.delete("/api/connections/claude", headers=admin)


def test_password_change_revokes_old_sessions(client, admin):
    client.post("/api/users", json={"email": "pw@oakcraft.in", "password": "First-Pass-2026!", "role": "viewer"}, headers=admin)
    h = login(client, "pw@oakcraft.in", "First-Pass-2026!")
    r = client.post("/api/auth/change-password", json={"current_password": "First-Pass-2026!", "new_password": "Second-Pass-2026!"},
                    headers=h)
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=h).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).status_code == 200


def test_api_token_read_only(client, admin):
    tok = client.post("/api/tokens", json={"name": "sheets", "role": "viewer"}, headers=admin).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get("/api/export/sheet-feed", headers=h).status_code == 200
    assert client.post("/api/keywords", json={"keyword": "abc"}, headers=h).status_code == 403


def test_audit_log_records_actions(client, admin):
    logs = client.get("/api/system/audit-logs", headers=admin).json()
    actions = {l["action"] for l in logs}
    assert "auth.login" in actions and "settings.updated" in actions


def test_production_requires_secrets(monkeypatch, tmp_path):
    from app.config import Settings
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("TEST_SITE_URL", raising=False)
    monkeypatch.setenv("ALLOW_PRIVATE_FETCH", "false")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    with pytest.raises(RuntimeError):
        Settings()
