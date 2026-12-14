"""Provider clients against simulated API responses (no network). Verifies parsing, the 'connected only after a
passing test' rule, failure handling, and that dashboards show real values only when a source is connected."""
import json

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.integrations import base
from app.integrations.registry import run_test
from app.models import ApiCache, Credential, MetricDaily, ServiceStatus
from app.settings_store import set_setting


@pytest.fixture
def clean(db):
    yield
    for m in (ServiceStatus, Credential, ApiCache, MetricDaily):
        db.query(m).delete()
    db.commit()


def sa_json():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    return json.dumps({"type": "service_account", "client_email": "seo@oakcraft-test.iam.gserviceaccount.com",
                       "private_key": pem, "token_uri": "https://oauth2.googleapis.com/token"})


def google_mocks(mock_http, prop="sc-domain:oakcraft.in"):
    mock_http("POST", "oauth2.googleapis.com/token", lambda r: httpx.Response(200, json={"access_token": "tok", "expires_in": 3600}))
    mock_http("GET", "webmasters/v3/sites", lambda r: httpx.Response(200, json={"siteEntry": [
        {"siteUrl": prop, "permissionLevel": "siteFullUser"}]}))

    def sa(req):
        body = json.loads(req.content)
        dims = body["dimensions"]
        if not dims:
            return httpx.Response(200, json={"rows": [{"clicks": 120, "impressions": 4000, "ctr": 0.03, "position": 14.2}]})
        if dims == ["date"]:
            return httpx.Response(200, json={"rows": [{"keys": ["2026-12-01"], "clicks": 10, "impressions": 300, "ctr": 0.033, "position": 12}]})
        if dims == ["query"]:
            return httpx.Response(200, json={"rows": [{"keys": ["office chair manufacturer"], "clicks": 30, "impressions": 900, "ctr": 0.033, "position": 2.4},
                                                      {"keys": ["ergonomic chair delhi"], "clicks": 5, "impressions": 400, "ctr": 0.012, "position": 11.6}]})
        keys = ["2026-12-01" if d == "date" else ("desktop" if d == "device" else "ind" if d == "country" else "x") for d in dims]
        return httpx.Response(200, json={"rows": [{"keys": keys, "clicks": 1, "impressions": 10, "ctr": 0.1, "position": 5}]})
    mock_http("POST", "searchAnalytics/query", sa)


def test_service_not_connected_without_credentials(db, clean):
    ok, msg = run_test(db, "claude")
    assert not ok and "No credentials" in msg
    assert not base.is_connected(db, "claude")


def test_gsc_connects_only_after_passing_test(db, clean, mock_http):
    set_setting(db, "gsc_property", "sc-domain:oakcraft.in")
    base.save_credentials(db, "google", {"service_account_json": sa_json()}, "test")
    assert not base.is_connected(db, "gsc")
    google_mocks(mock_http)
    ok, msg = run_test(db, "gsc")
    assert ok, msg
    assert base.is_connected(db, "gsc")
    from app.services import analytics as an
    rng = an.resolve_range("30d")
    t = an.gsc_totals(db, rng["start"], rng["end"])
    assert t == {"clicks": 120, "impressions": 4000, "ctr": 0.03, "position": 14.2}
    counts = an.ranking_counts(db, rng["start"], rng["end"])
    assert counts["top3"] == 1 and counts["top20"] == 2


def test_gsc_wrong_property_fails(db, clean, mock_http):
    set_setting(db, "gsc_property", "sc-domain:oakcraft.in")
    base.save_credentials(db, "google", {"service_account_json": sa_json()}, "test")
    google_mocks(mock_http, prop="https://someone-else.com/")
    ok, msg = run_test(db, "gsc")
    assert not ok and "cannot see property" in msg
    assert db.get(ServiceStatus, "gsc").status == "failed"


def test_dashboard_values_come_only_from_connected_sources(client, admin, db, clean, mock_http):
    d = client.get("/api/dashboard", headers=admin).json()
    cards = {c["key"]: c for c in d["cards"]}
    for k in ("clicks", "impressions", "visitors", "backlinks", "leads"):
        assert cards[k]["available"] is False and cards[k]["value"] is None and cards[k]["reason"]
    assert len(d["cards"]) == 16
    set_setting(db, "gsc_property", "sc-domain:oakcraft.in")
    base.save_credentials(db, "google", {"service_account_json": sa_json()}, "test")
    google_mocks(mock_http)
    assert run_test(db, "gsc")[0]
    d = client.get("/api/dashboard", headers=admin).json()
    cards = {c["key"]: c for c in d["cards"]}
    assert cards["clicks"]["value"] == 120 and "Search Console" in cards["clicks"]["source"]
    assert cards["clicks"]["basis"] == "verified"
    assert cards["visitors"]["available"] is False  # GA4 still not connected


def test_ga4_report_parsing(db, clean, mock_http):
    from app.integrations.google import Analytics4
    set_setting(db, "ga4_property_id", "123456")
    base.save_credentials(db, "google", {"service_account_json": sa_json()}, "test")
    google_mocks(mock_http)
    mock_http("POST", ":runReport", lambda r: httpx.Response(200, json={
        "dimensionHeaders": [], "metricHeaders": [{"name": "activeUsers"}], "rows": [{"dimensionValues": [], "metricValues": [{"value": "42"}]}]}))
    ok, msg = run_test(db, "ga4")
    assert ok and "42" in msg
    with Analytics4(db) as ga:
        assert ga.property == "properties/123456"


def test_claude_and_json_extraction(db, clean, mock_http):
    from app.integrations.claude import Claude, extract_json
    base.save_credentials(db, "claude", {"api_key": "sk-test"}, "t")
    mock_http("POST", "api.anthropic.com/v1/messages", lambda r: httpx.Response(200, json={
        "content": [{"type": "text", "text": "```json\n{\"proposed_value\": \"Hi\"}\n```"}], "usage": {"input_tokens": 5, "output_tokens": 3}}))
    assert run_test(db, "claude")[0]
    with Claude(db) as c:
        assert c.complete_json("sys", "p") == {"proposed_value": "Hi"}
    assert extract_json('noise {"a": 1} trailing') == {"a": 1}
    from app.models import ApiUsage
    assert db.query(ApiUsage).filter_by(provider="claude").order_by(ApiUsage.id.desc()).first().units == 8


def test_provider_error_and_retry_logging(db, clean, mock_http, monkeypatch):
    from app.integrations.dataforseo import DataForSEO
    from app.models import ApiUsage
    import app.integrations.base as b
    monkeypatch.setattr(b.time, "sleep", lambda s: None)
    base.save_credentials(db, "dataforseo", {"login": "l", "password": "p"}, "t")
    n = {"c": 0}

    def flaky(req):
        n["c"] += 1
        return httpx.Response(503, text="busy") if n["c"] < 2 else httpx.Response(200, json={
            "status_code": 20000, "cost": 0, "tasks": [{"status_code": 20000, "result": [{"money": {"balance": 12.5}}]}]})
    mock_http("GET", "appendix/user_data", flaky)
    ok, msg = run_test(db, "dataforseo")
    assert ok and "12.5" in msg and n["c"] == 2
    assert db.query(ApiUsage).filter_by(provider="dataforseo", ok=False).count() >= 1

    serp = {"status_code": 20000, "cost": 0.002, "tasks": [{"status_code": 20000, "result": [{"check_url": "u", "items": [
        {"type": "organic", "rank_group": 1, "domain": "www.greensoul.online", "url": "https://greensoul.online/x"},
        {"type": "people_also_ask"},
        {"type": "organic", "rank_group": 7, "domain": "oakcraft.in", "url": "https://oakcraft.in/collections/chairs"}]}]}]}
    mock_http("POST", "serp/google/organic", lambda r: httpx.Response(200, json=serp))
    with DataForSEO(db) as d:
        s = d.serp_organic("office chair", location_name="India")
        assert d.position_for(s, "oakcraft.in") == (7, "https://oakcraft.in/collections/chairs")
        assert d.position_for(s, "greensoul.online")[0] == 1
        assert "people_also_ask" in s["features"]
    mock_http("POST", "serp/google/organic", lambda r: httpx.Response(200, json={"status_code": 40200, "status_message": "Payment Required."}))
    from app.errors import ProviderError
    with DataForSEO(db) as d, pytest.raises(ProviderError):
        d.serp_organic("x", location_name="India")


def test_pagespeed_parsing():
    from app.integrations.pagespeed import parse_psi
    sample = {"lighthouseResult": {"finalDisplayedUrl": "https://oakcraft.in/", "categories": {
        "performance": {"score": 0.42, "auditRefs": [{"id": "largest-contentful-paint"}]}, "seo": {"score": 0.92, "auditRefs": []}},
        "audits": {"largest-contentful-paint": {"numericValue": 5100.4, "score": 0.1, "title": "LCP", "scoreDisplayMode": "numeric"}}},
        "loadingExperience": {"overall_category": "SLOW", "metrics": {
            "LARGEST_CONTENTFUL_PAINT_MS": {"percentile": 4300, "category": "SLOW"},
            "CUMULATIVE_LAYOUT_SHIFT_SCORE": {"percentile": 12, "category": "AVERAGE"}}}}
    r = parse_psi(sample)
    assert r["performance"] == 42 and r["seo"] == 92 and r["lab"]["lcp_ms"] == 5100
    assert r["field"]["page"]["lcp_ms"]["p75"] == 4300 and r["field"]["page"]["cls"]["p75"] == 0.12
    from app.services.audit_engine import psi_issues
    codes = {i["code"] for i in psi_issues([{**r, "strategy": "mobile", "url": "https://oakcraft.in/"}])}
    assert {"CWV_LCP_POOR", "PERF_SCORE_LOW"} <= codes


def test_shopify_url_mapping():
    from app.errors import BadInput
    from app.integrations.shopify import resource_from_url
    assert resource_from_url("https://oakcraft.in/products/x-chair") == ("product", "x-chair")
    assert resource_from_url("https://oakcraft.in/collections/chairs/products/x-chair") == ("product", "x-chair")
    assert resource_from_url("https://oakcraft.in/collections/mesh-series") == ("collection", "mesh-series")
    assert resource_from_url("https://oakcraft.in/blogs/buying-guides/how-to") == ("article", "how-to")
    with pytest.raises(BadInput):
        resource_from_url("https://oakcraft.in/")
