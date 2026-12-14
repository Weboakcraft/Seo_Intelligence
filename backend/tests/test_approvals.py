"""Strict approval mode: nothing reaches the website without an explicit, version-bound approval."""
import json

import httpx
import pytest

from tests.conftest import FIXTURE_URL


def mk(client, h, **kw):
    body = {"category": "on_page", "change_type": "seo_title", "url": FIXTURE_URL + "products/good-chair",
            "existing_value": "old", "proposed_value": "New Title | Oakcraft", "reason": "test reason", "priority": "Medium"}
    body.update(kw)
    r = client.post("/api/approvals", json=body, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_full_manual_lifecycle_with_verification(client, admin):
    # value that IS on the live fixture page -> verification passes
    p = mk(client, admin, proposed_value="Good Ergonomic Mesh Office Chair")
    assert p["state"] == "Pending" and p["change_code"].startswith("CHG-")
    pid = p["id"]
    # cannot implement before approval
    assert client.post(f"/api/approvals/{pid}/implement", headers=admin).status_code == 409
    # approval bound to version + hash
    bad = client.post(f"/api/approvals/{pid}/approve", json={"version": p["version"], "content_hash": "0" * 64}, headers=admin)
    assert bad.status_code == 409
    ok = client.post(f"/api/approvals/{pid}/approve", json={"version": p["version"], "content_hash": p["content_hash"]}, headers=admin)
    assert ok.status_code == 200 and ok.json()["state"] == "Approved"
    # CMS publishing disabled -> manual implementation package
    r = client.post(f"/api/approvals/{pid}/implement", headers=admin).json()
    assert r["result"]["mode"] == "manual" and r["proposal"]["implementation_status"] == "Manual Action Required"
    pkg = client.get(f"/api/approvals/{pid}/package", headers=admin)
    assert pkg.status_code == 200 and "Approved value" in pkg.text
    r = client.post(f"/api/approvals/{pid}/mark-applied", json={"note": "done in Shopify"}, headers=admin).json()
    assert r["result"]["verification"]["ok"] is True
    assert r["proposal"]["state"] == "Verified"
    hist = client.get(f"/api/approvals/{pid}", headers=admin).json()["events"]
    assert [e["event"] for e in hist][:3] == ["created", "approved", "implementation_package_ready"]
    assert hist[-1]["event"] == "verified"


def test_verification_failure_is_reported(client, admin):
    p = mk(client, admin, proposed_value="A title that is not on the page")
    client.post(f"/api/approvals/{p['id']}/approve", json={"version": p["version"], "content_hash": p["content_hash"]}, headers=admin)
    client.post(f"/api/approvals/{p['id']}/implement", headers=admin)
    r = client.post(f"/api/approvals/{p['id']}/mark-applied", json={}, headers=admin).json()
    assert r["result"]["verification"]["ok"] is False
    assert r["proposal"]["state"] == "Failed"  # never claimed as done


def test_edit_after_approval_voids_it(client, admin):
    p = mk(client, admin)
    client.post(f"/api/approvals/{p['id']}/approve", json={"version": 1, "content_hash": p["content_hash"]}, headers=admin)
    e = client.patch(f"/api/approvals/{p['id']}", json={"proposed_value": "Edited Title | Oakcraft"}, headers=admin).json()
    assert e["version"] == 2 and e["state"] == "Pending" and not e["approval_valid"]
    assert any(ev["detail"].get("previous_approval_voided") for ev in e["events"])
    assert client.post(f"/api/approvals/{p['id']}/implement", headers=admin).status_code == 409
    # approving with the old version is rejected
    assert client.post(f"/api/approvals/{p['id']}/approve", json={"version": 1, "content_hash": p["content_hash"]},
                       headers=admin).status_code == 409


def test_high_risk_needs_separate_confirmation(client, admin):
    p = mk(client, admin, change_type="redirect", category="technical", proposed_value="301 redirect /old → /new")
    assert p["risk_level"] in ("high", "critical") and p["high_risk"]
    client.post(f"/api/approvals/{p['id']}/approve", json={"version": 1, "content_hash": p["content_hash"]}, headers=admin)
    r = client.post(f"/api/approvals/{p['id']}/implement", headers=admin)
    assert r.status_code == 409 and "CONFIRM" in r.json()["error"]
    assert client.post(f"/api/approvals/{p['id']}/confirm-high-risk", json={"typed": "yes"}, headers=admin).status_code == 422
    ok = client.post(f"/api/approvals/{p['id']}/confirm-high-risk", json={"typed": f"CONFIRM {p['change_code']}"}, headers=admin)
    assert ok.status_code == 200
    r = client.post(f"/api/approvals/{p['id']}/implement", headers=admin).json()
    assert r["result"]["mode"] == "manual"  # redirects are never applied through an API


def test_only_admin_can_approve(client, users):
    p = mk(client, users["manager"])
    for role in ("manager", "analyst", "viewer"):
        r = client.post(f"/api/approvals/{p['id']}/approve", json={"version": 1, "content_hash": p["content_hash"]},
                        headers=users[role])
        assert r.status_code == 403


def test_reject_and_save_for_later(client, admin):
    p = mk(client, admin)
    assert client.post(f"/api/approvals/{p['id']}/save-for-later", json={"note": "next month"}, headers=admin).json()["approval_status"] == "Saved for Later"
    r = client.post(f"/api/approvals/{p['id']}/reject", json={"note": "not needed"}, headers=admin).json()
    assert r["state"] == "Rejected"


def test_revision_without_claude_is_recorded(client, admin):
    p = mk(client, admin)
    r = client.post(f"/api/approvals/{p['id']}/request-revision", json={"instructions": "shorter please"}, headers=admin).json()
    assert r["approval_status"] == "Revision Requested"
    assert any(e["event"] == "revision_pending" for e in r["events"])


def test_automation_can_never_implement(db, client, admin):
    from app.errors import Forbidden
    from app.services import approvals
    p = mk(client, admin)
    prop = approvals.get_proposal(db, p["id"])
    for actor in ("scheduler", "system", "ai"):
        with pytest.raises(Forbidden):
            approvals.implement(db, prop, actor)


def test_change_outside_site_rejected(client, admin):
    r = client.post("/api/approvals", json={"category": "on_page", "change_type": "seo_title", "url": "https://evil.example/x",
                                            "proposed_value": "x", "reason": "abc"}, headers=admin)
    assert r.status_code == 422


def test_shopify_api_path_requires_flag_and_writes_only_seo_fields(client, admin, db, mock_http):
    """With CMS publishing enabled + Shopify connected, an approved title is written via metafieldsSet only."""
    from app.config import get_settings
    from app.integrations.base import save_credentials, set_test_result
    calls = []

    def gql(req):
        body = json.loads(req.content)
        calls.append(body["query"])
        if "products(first" in body["query"]:
            return httpx.Response(200, json={"data": {"products": {"nodes": [
                {"id": "gid://shopify/Product/1", "title": "Good", "handle": "good-chair", "seoTitle": {"value": "Old"},
                 "seoDesc": None}]}}})
        if "metafieldsSet" in body["query"]:
            assert body["variables"]["m"][0]["key"] == "title_tag"
            return httpx.Response(200, json={"data": {"metafieldsSet": {"metafields": [{"key": "title_tag", "value": "x"}],
                                                                        "userErrors": []}}})
        return httpx.Response(400, json={"errors": "unexpected"})
    mock_http("POST", "myshopify.com", gql)
    save_credentials(db, "shopify", {"shop_domain": "oakcraft-test.myshopify.com", "admin_token": "shpat_x"}, "test")
    set_test_result(db, "shopify", True, "mock")
    s = get_settings()
    p = mk(client, admin, proposed_value="Good Ergonomic Mesh Office Chair")
    assert p["implementation_method"] == "shopify_api"
    client.post(f"/api/approvals/{p['id']}/approve", json={"version": 1, "content_hash": p["content_hash"]}, headers=admin)
    # flag off -> manual even though Shopify is connected
    r = client.post(f"/api/approvals/{p['id']}/implement", headers=admin).json()
    assert r["result"]["mode"] == "manual"
    p2 = mk(client, admin, proposed_value="Good Ergonomic Mesh Office Chair", url=FIXTURE_URL + "products/dup-chair")
    client.post(f"/api/approvals/{p2['id']}/approve", json={"version": 1, "content_hash": p2["content_hash"]}, headers=admin)
    s.cms_publish_enabled = True
    try:
        r = client.post(f"/api/approvals/{p2['id']}/implement", headers=admin).json()
    finally:
        s.cms_publish_enabled = False
    assert r["result"]["mode"] == "api" and r["result"]["ok"]
    assert any("metafieldsSet" in c for c in calls)
    assert not any(w in " ".join(calls) for w in ("productDelete", "productUpdate", "urlRedirect", "themeFile"))
    # the fixture dup-chair page does not show this title, so it is Implemented but NOT Verified
    assert r["proposal"]["state"] == "Implemented"
    db.query(__import__("app.models", fromlist=["ServiceStatus"]).ServiceStatus).filter_by(service="shopify").delete()
    db.commit()


def test_prepare_fix_from_issue_rule_based(client, admin, audit_id, db):
    from app.models import Issue
    i = db.query(Issue).filter_by(audit_id=audit_id, code="PAGE_404").first()
    r = client.post(f"/api/issues/{i.id}/prepare-fix", headers=admin)
    assert r.status_code == 200
    d = r.json()
    assert d["change_type"] == "redirect" and d["high_risk"] and d["state"] == "Pending"
    i2 = db.query(Issue).filter_by(audit_id=audit_id, code="IMG_ALT_MISSING").first()
    r = client.post(f"/api/issues/{i2.id}/prepare-fix", headers=admin)
    assert r.status_code == 409 and r.json()["code"] == "not_connected"  # AI needed, nothing fabricated
