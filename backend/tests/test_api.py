"""End-to-end API smoke test of every module with nothing external connected: every endpoint either works on
local data or says clearly which connection is missing."""
from tests.conftest import FIXTURE_URL


def test_modules_without_external_connections(client, admin, audit_id):
    ok = lambda r: r.status_code == 200 or (_ for _ in ()).throw(AssertionError(f"{r.request.url}: {r.status_code} {r.text[:300]}"))
    for path in ("/api/auth/me", "/api/dashboard?preset=7d", "/api/dashboard?preset=custom&start=2026-10-01&end=2026-10-31",
                 "/api/audits", "/api/audits/latest", f"/api/audits/{audit_id}", f"/api/audits/{audit_id}/pages",
                 "/api/technical", "/api/approvals", "/api/actions", "/api/automation", "/api/keywords",
                 "/api/rankings", "/api/rankings?source=gsc", "/api/competitors", "/api/competitors/compare",
                 "/api/competitors/gaps", "/api/backlinks/overview", "/api/backlinks/list", "/api/outreach", "/api/local",
                 "/api/analytics?preset=30d", "/api/content", "/api/onpage", "/api/assistant/sessions", "/api/reports",
                 "/api/alerts", "/api/settings", "/api/connections", "/api/users", "/api/tokens", "/api/system/audit-logs",
                 "/api/system/api-usage", "/api/system/errors", "/api/system/backups", "/api/export/sheet-feed"):
        ok(client.get(path, headers=admin))
    nc = lambda r: r.status_code == 409 and r.json()["code"] == "not_connected"
    assert nc(client.post("/api/content/generate", json={"content_type": "blog", "topic": "Office chair buying guide"}, headers=admin))
    s = client.post("/api/assistant/sessions", headers=admin).json()
    assert nc(client.post(f"/api/assistant/sessions/{s['id']}/messages", json={"question": "What should I fix first?"}, headers=admin))
    assert nc(client.post("/api/backlinks/refresh", headers=admin))
    assert nc(client.post("/api/rankings/track", headers=admin))
    assert nc(client.post("/api/competitors/strategy", headers=admin))
    assert client.get("/api/analytics", headers=admin).json()["connected"] == {"gsc": False, "ga4": False}


def test_keyword_crud_and_scoring(client, admin):
    r = client.post("/api/keywords", json={"keyword": "Office Chair Manufacturer in Delhi", "tracked": True}, headers=admin)
    assert r.status_code == 200
    k = r.json()
    assert k["keyword"] == "office chair manufacturer in delhi"
    assert k["search_volume"] is None and k["volume_label"] == "not available"  # never invented
    assert "local" in k["flags"] and "buyer_intent" in k["flags"]
    p = client.patch(f"/api/keywords/{k['id']}", json={"intent": "commercial"}, headers=admin).json()
    assert p["intent"] == "commercial" and p["opportunity_partial"] is True
    bad = client.patch(f"/api/keywords/{k['id']}", json={"target_url": "https://elsewhere.com/x"}, headers=admin)
    assert bad.status_code == 422
    assert client.delete(f"/api/keywords/{k['id']}", headers=admin).status_code == 200


def test_competitor_research_only(client, admin):
    r = client.post("/api/competitors", json={"domain": "https://www.GreenSoul.online/chairs", "name": "Green Soul"}, headers=admin)
    assert r.status_code == 200 and r.json()["domain"] == "greensoul.online"
    assert client.post("/api/competitors", json={"domain": "greensoul.online"}, headers=admin).status_code == 409
    assert client.post(f"/api/competitors/{r.json()['id']}/refresh", headers=admin).json()["code"] == "not_connected"


def test_onpage_rule_based_analysis(client, admin):
    r = client.post("/api/onpage/analyze", json={"url": FIXTURE_URL + "products/no-title-chair", "keyword": "leatherette chair"},
                    headers=admin)
    assert r.status_code == 200, r.text
    d = r.json()
    assert 0 <= d["score_before"] <= 100 and d["findings"]
    assert "unavailable" in d["after"]  # no Claude -> no invented rewrite
    md = client.get(f"/api/onpage/{d['id']}/download", headers=admin)
    assert md.status_code == 200 and "Findings" in md.text


def test_local_seo_listing_and_nap(client, admin):
    r = client.post("/api/local/listings", json={"directory": "Test directory", "url": FIXTURE_URL + "pages/about"}, headers=admin)
    lid = r.json()["id"]
    c = client.post(f"/api/local/listings/{lid}/check", headers=admin).json()
    assert c["fetch_status"] == "HTTP 200"
    loc = client.get("/api/local", headers=admin).json()
    assert {x["city"] for x in loc["cities"]} >= {"Delhi", "Noida", "Gurgaon"}


def test_action_plan_update(client, admin, audit_id):
    items = client.get("/api/actions", headers=admin).json()
    t = items["top10"][0]
    r = client.patch(f"/api/actions/{t['id']}", json={"status": "In Progress", "assigned_to": "Ankush"}, headers=admin).json()
    assert r["status"] == "In Progress" and r["assigned_to"] == "Ankush"
    assert client.patch(f"/api/actions/{t['id']}", json={"status": "Done"}, headers=admin).status_code == 422


def test_disavow_is_manual_and_approved_only(client, admin):
    r = client.post("/api/backlinks/disavow-proposals", json={"entry": "domain:spam-links.xyz",
                                                               "evidence": "Casino anchors on 300 auto-generated pages, spam score 92."},
                    headers=admin)
    assert r.status_code == 200 and r.json()["change_type"] == "disavow" and r.json()["high_risk"]
    txt = client.get("/api/backlinks/disavow.txt", headers=admin).text
    assert "spam-links.xyz" not in txt.split("never submits it.")[1]  # not approved yet -> not in file
    p = r.json()
    client.post(f"/api/approvals/{p['id']}/approve", json={"version": 1, "content_hash": p["content_hash"]}, headers=admin)
    txt = client.get("/api/backlinks/disavow.txt", headers=admin).text
    assert "domain:spam-links.xyz" not in txt  # still needs the separate high-risk confirmation
    client.post(f"/api/approvals/{p['id']}/confirm-high-risk", json={"typed": f"CONFIRM {p['change_code']}"}, headers=admin)
    assert "domain:spam-links.xyz" in client.get("/api/backlinks/disavow.txt", headers=admin).text


def test_validation_errors_are_clean(client, admin):
    r = client.post("/api/keywords", json={"keyword": ""}, headers=admin)
    assert r.status_code == 422 and r.json()["code"] == "invalid_input"
    r = client.get("/api/dashboard?preset=bogus", headers=admin)
    assert r.status_code == 422
