"""The crawler + audit engine against the fixture site, which contains deliberate SEO problems."""
from app.models import ActionItem, AuditRun, CrawledPage, Issue

EXPECTED = {
    "TITLE_MISSING", "TITLE_TOO_LONG", "META_DESC_MISSING", "META_DESC_DUPLICATE", "H1_MISSING", "H1_MULTIPLE",
    "IMG_ALT_MISSING", "IMG_LARGE", "BROKEN_INTERNAL_LINK", "BROKEN_EXTERNAL_LINK", "LINK_TO_REDIRECT", "PAGE_404",
    "REDIRECT_CHAIN", "REDIRECT_302", "CANONICAL_BROKEN", "NOINDEX_IN_SITEMAP", "BLOCKED_IN_SITEMAP", "SITEMAP_INVALID",
    "SITEMAP_BAD_URL", "ORPHAN_PAGE", "THIN_CONTENT", "DUPLICATE_CONTENT", "URL_UPPERCASE", "URL_UNDERSCORE",
    "SCHEMA_INVALID", "SCHEMA_PRODUCT_INCOMPLETE", "SCHEMA_ORG_MISSING", "VIEWPORT_MISSING", "NESTED_PRODUCT_LINKS",
    "URL_PARAMETERS",
}


def test_all_planted_issues_detected(db, audit_id):
    codes = {c for (c,) in db.query(Issue.code).filter_by(audit_id=audit_id).distinct()}
    missing = EXPECTED - codes
    assert not missing, f"not detected: {missing}"


def test_no_false_positives_on_good_page(db, audit_id):
    good = [i.code for i in db.query(Issue).filter(Issue.audit_id == audit_id, Issue.url.like("%/products/good-chair"))]
    bad = {"TITLE_MISSING", "TITLE_TOO_LONG", "TITLE_TOO_SHORT", "META_DESC_MISSING", "H1_MISSING", "H1_MULTIPLE",
           "SCHEMA_PRODUCT_MISSING", "SCHEMA_PRODUCT_INCOMPLETE", "IMG_ALT_MISSING", "THIN_CONTENT", "VIEWPORT_MISSING",
           "CANONICAL_MISSING", "SCHEMA_BREADCRUMB_MISSING"}
    assert not (set(good) & bad), good


def test_issue_records_are_complete(db, audit_id):
    from app.services import issue_catalog as cat
    for i in db.query(Issue).filter_by(audit_id=audit_id):
        c = cat.get(i.code)
        assert i.url and i.severity in ("critical", "high", "medium", "low") and i.priority in ("P1", "P2", "P3", "P4")
        assert c["impact"] and c["solution"] and c["implementation"]


def test_robots_respected_and_scores(db, audit_id):
    a = db.get(AuditRun, audit_id)
    assert a.status == "completed"
    assert 0 <= a.health_score <= 100 and 0 <= a.technical_score <= 100
    assert a.overall_score == a.health_score  # no PageSpeed connected -> no blending, nothing invented
    urls = {u for (u,) in db.query(CrawledPage.url).filter_by(audit_id=audit_id)}
    assert not any(u.endswith("/pages/blocked") for u in urls), "robots.txt-disallowed page was fetched"
    assert a.summary["data_sources"] == {"crawler": True, "pagespeed": False, "gsc_url_inspection": False}
    tech = a.technical
    assert tech["robots"]["status"] == 200 and tech["sitemaps"]["url_count"] >= 8
    assert tech["nested_product_links"] >= 1 and tech["crawl_budget_recommendations"]


def test_action_plan_created_from_audit(db, audit_id):
    tasks = db.query(ActionItem).filter_by(source="audit").all()
    assert tasks and all(t.task_code.startswith("SEO-") for t in tasks)
    assert all(t.before_status for t in tasks)


def test_score_function_monotonic():
    from app.services.audit_engine import compute_scores
    few = compute_scores([{"code": "TITLE_MISSING", "url": "a"}], 10)["health"]
    many = compute_scores([{"code": "TITLE_MISSING", "url": str(i)} for i in range(10)] +
                          [{"code": "PAGE_5XX", "url": "x"}], 10)["health"]
    assert 0 < many < few <= 100


def test_issue_api_and_filters(client, admin, audit_id):
    r = client.get(f"/api/audits/{audit_id}/issues?severity=high&size=500", headers=admin).json()
    assert r["total"] > 0 and all(i["severity"] == "high" for i in r["items"])
    it = r["items"][0]
    for k in ("issue_id", "url", "description", "impact", "severity", "solution", "approval_status", "verification_status"):
        assert k in it
    tech = client.get("/api/technical", headers=admin).json()
    assert tech["available"] and tech["history"]
    csv = client.get(f"/api/audits/{audit_id}/issues.csv", headers=admin)
    assert csv.status_code == 200 and "Recommended fix" in csv.text
