"""Reports: 20-section PDF, XLSX, CSV, duplicate protection and a large stress report."""
import zipfile

from openpyxl import load_workbook
from pypdf import PdfReader

from app.models import AuditRun, ChangeProposal, Issue, Keyword, Report, utcnow
from app.services import issue_catalog as cat
from app.services import reports
from app.services.report_data import SECTIONS


def _text(path):
    return "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)


def test_monthly_report_all_sections_and_exports(db, audit_id):
    rep = reports.generate(db, "monthly", by="test", log=lambda m: None)
    assert rep.status == "completed" and rep.pages >= 8
    text = _text(rep.pdf_path)
    for n, (_, title) in enumerate(SECTIONS, start=2):
        assert f"{n}. {title}" in text, title
    assert "SEO PERFORMANCE &" in text and "OAKCRAFT FURNITURE" in text
    assert f"Page 2 of {rep.pages}" in text and f"Page {rep.pages} of {rep.pages}" in text
    assert "Data not available" in text  # GSC etc. not connected -> stated, not invented
    wb = load_workbook(rep.xlsx_path)
    assert "summary" in wb.sheetnames and "issue_types" in wb.sheetnames
    with zipfile.ZipFile(rep.csv_path) as z:
        assert "summary.csv" in z.namelist() and "pending_approvals.csv" in z.namelist()


def test_scheduled_report_not_duplicated(db, audit_id):
    a = reports.generate(db, "weekly", scheduled=True, log=lambda m: None)
    b = reports.generate(db, "weekly", scheduled=True, log=lambda m: None)
    assert a.id == b.id
    c = reports.generate(db, "weekly", by="manual", log=lambda m: None)  # manual regenerate = new revision
    assert c.id != a.id and c.revision == a.revision + 1


def test_large_audit_report_renders_cleanly(db):
    """Stress test with synthetic rows that exist only in the test database: 3,000 issues with long URLs,
    300 keywords, 120 proposals."""
    a = AuditRun(site_url="test", status="completed", trigger="test", pages_crawled=1500, health_score=41,
                 technical_score=55, overall_score=41, finished_at=utcnow(),
                 summary={"by_severity": {"critical": 50, "high": 900, "medium": 1200, "low": 850}, "html_pages": 1500,
                          "score_drivers": [], "score_formula": "test"}, technical={"crawl_budget_recommendations": ["x"] * 5})
    db.add(a)
    db.flush()
    codes = list(cat.CATALOG)
    for i in range(3000):
        c = cat.get(codes[i % len(codes)])
        db.add(Issue(audit_id=a.id, code=c["code"], category=c["category"], name=c["name"], severity=c["severity"],
                     priority="P2", url=f"https://oakcraft.in/collections/office-chairs/products/stress-test-very-long-handle-name-{i}"
                                        f"-ergonomic-high-back-mesh-chair-with-adjustable-lumbar-support?variant={i}",
                     description=c["description"], detail={}))
    for i in range(300):
        db.add(Keyword(keyword=f"stress keyword number {i} office chair", search_volume=1000 + i, keyword_difficulty=30,
                       intent="commercial", opportunity_score=50 + i % 50, recommended_action="Optimise " * 30))
    for i in range(120):
        db.add(ChangeProposal(change_code=f"STRESS-{i}", category="on_page", change_type="seo_title",
                              url=f"https://oakcraft.in/products/p{i}", proposed_value="T " * 120, reason="r",
                              content_hash="x", risk_level="low", priority="Medium"))
    db.commit()
    try:
        rep = reports.generate(db, "audit", by="test", log=lambda m: None)
        assert rep.status == "completed"
        assert rep.pages > 60, rep.pages
        text = _text(rep.pdf_path)
        assert "Appendix — Full Issue List" in text
        assert "ISS-" in text and f"Page {rep.pages} of {rep.pages}" in text
        wb = load_workbook(rep.xlsx_path, read_only=True)
        assert wb["all_issues"].max_row == 3001
    finally:
        db.query(ChangeProposal).filter(ChangeProposal.change_code.like("STRESS-%")).delete(synchronize_session=False)
        db.query(Keyword).filter(Keyword.keyword.like("stress keyword%")).delete(synchronize_session=False)
        db.query(Report).filter_by(kind="audit").delete()
        db.delete(a)
        db.commit()


def test_report_api_and_compare(client, admin, audit_id, db):
    r = client.post("/api/reports", json={"kind": "custom", "start": "2026-11-01", "end": "2026-11-30"}, headers=admin)
    assert r.status_code == 202
    import time
    for _ in range(120):
        rows = [x for x in client.get("/api/reports?kind=custom", headers=admin).json() if x["status"] != "running"]
        if rows:
            break
        time.sleep(0.5)
    rid = rows[0]["id"]
    assert rows[0]["status"] == "completed", rows[0]
    for fmt in ("pdf", "xlsx", "csv"):
        d = client.get(f"/api/reports/{rid}/download/{fmt}", headers=admin)
        assert d.status_code == 200 and len(d.content) > 1000
    assert client.get(f"/api/reports/{rid}/csv/summary", headers=admin).status_code == 200
    other = db.query(Report).filter(Report.id != rid, Report.status == "completed").first()
    cmp = client.get(f"/api/reports/compare?a={other.id}&b={rid}", headers=admin).json()
    assert "kpis" in cmp and "issue_changes" in cmp
    bad = client.post("/api/reports", json={"kind": "custom", "start": "2026-12-10", "end": "2026-11-01"}, headers=admin)
    assert bad.status_code in (400, 422)
