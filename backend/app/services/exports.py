"""Excel (XLSX) and CSV exports of a report snapshot."""
from __future__ import annotations

import csv
import io
import zipfile

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="161A22")
HEADER_FONT = Font(bold=True, color="FFFFFF")


def datasets(data: dict) -> dict[str, tuple[list[str], list[list]]]:
    """Every tabular dataset in the report, as (headers, rows)."""
    out: dict[str, tuple[list[str], list[list]]] = {}
    m = data.get("meta", {})
    out["summary"] = (["Metric", "Current", "Previous", "Change %", "Source", "Basis"],
                      [[k["label"], k.get("current"), k.get("previous"), k.get("change_pct"), k.get("source"), k.get("basis")]
                       for k in data.get("kpis", [])])
    ta = data.get("technical_audit") or {}
    if ta.get("available"):
        out["issue_types"] = (["Code", "Issue", "Category", "Severity", "Priority", "URLs", "Recommended fix", "Example URL"],
                              [[r["code"], r["issue"], r["category"], r["severity"], r["priority"], r["pages"], r["fix"], r["example"]]
                               for r in ta["issue_types"]])
    if data.get("full_issue_list"):
        out["all_issues"] = (["Issue ID", "Issue", "Category", "Severity", "Priority", "URL", "Recommended fix"],
                             [[r["id"], r["issue"], r["category"], r["severity"], r["priority"], r["url"], r["fix"]]
                              for r in data["full_issue_list"]])
    ci = data.get("critical_issues") or {}
    if ci.get("available"):
        out["critical_issues"] = (["Severity", "Issue", "URL", "Fix"], [[r["severity"], r["issue"], r["url"], r["fix"]] for r in ci["rows"]])
    sp = data.get("search_performance") or {}
    if sp.get("available"):
        out["top_queries"] = (["Query", "Clicks", "Impressions", "CTR", "Position"],
                              [[q["query"], q["clicks"], q["impressions"], round(q["ctr"], 4), round(q["position"], 2)]
                               for q in sp.get("top_queries", [])])
    for key, name in (("top_pages", "top_pages"), ("underperforming_pages", "underperforming_pages")):
        sec = data.get(key) or {}
        if sec.get("available"):
            out[name] = (["Page", "Clicks", "Impressions", "CTR", "Position", "Reasons"],
                         [[r["page"], r["clicks"], r["impressions"], round(r["ctr"], 4), round(r["position"], 2),
                           "; ".join(r.get("reasons", []))] for r in sec["rows"]])
    kr = data.get("keyword_rankings") or {}
    for src, s in (kr.get("sources") or {}).items():
        out[f"rankings_{src}"] = (["Keyword", "Position", "Change 1d", "Change 7d", "Change 30d", "Source"],
                                  [[r["keyword"], r["position"], r["change_1d"], r["change_7d"], r["change_30d"], s["source_label"]]
                                   for r in s["rows"]])
    ko = data.get("keyword_opportunities") or {}
    if ko.get("available"):
        out["keyword_opportunities"] = (["Keyword", "Search volume (estimate)", "Difficulty (estimate)", "Intent", "GSC position",
                                         "Opportunity score", "Partial score", "Recommended action", "Target URL"],
                                        [[r["keyword"], r["volume"], r["difficulty"], r["intent"], r["position"], r["score"],
                                          r["partial"], r["action"], r["target_url"]] for r in ko["rows"]])
    bl = data.get("backlinks") or {}
    if bl.get("available"):
        out["referring_domains"] = (["Domain", "Rank", "Backlinks", "Spam score"],
                                    [[r.get("domain"), r.get("rank"), r.get("backlinks"), r.get("spam_score")]
                                     for r in bl.get("referring_domains", [])])
    co = data.get("competitors") or {}
    if co.get("available"):
        out["competitors"] = (["Domain", "Organic keywords (est.)", "Traffic (est.)", "Top 3 (est.)", "Top 10 (est.)",
                               "Backlinks (est.)", "Referring domains (est.)"],
                              [[c["domain"], (c.get("overview") or {}).get("organic_keywords"),
                                (c.get("overview") or {}).get("estimated_traffic"), (c.get("overview") or {}).get("top3"),
                                (c.get("overview") or {}).get("top10"), (c.get("backlinks") or {}).get("backlinks"),
                                (c.get("backlinks") or {}).get("referring_domains")] for c in co.get("columns", [])])
    lo = data.get("local_seo") or {}
    if lo.get("available"):
        out["local_seo"] = (["City", "Dedicated pages", "Maps position", "Local keywords", "Recommendation"],
                            [[c["city"], c["dedicated_pages"], c["maps_position"], c["keywords"], c["recommendation"]]
                             for c in lo["cities"]])
    pa = data.get("pending_approvals") or {}
    out["pending_approvals"] = (["Change ID", "Type", "URL", "State", "Risk", "Priority", "Proposed value", "Created"],
                                [[r["id"], r["type"], r["url"], r["state"], r["risk"], r["priority"], r["proposed"], r["created"]]
                                 for r in pa.get("rows", [])])
    ic = data.get("implemented_changes") or {}
    out["implemented_changes"] = (["Change ID", "Type", "URL", "State", "Approved by", "Approved value", "Verified", "Live check"],
                                  [[r["id"], r["type"], r["url"], r["state"], r["approved_by"], r["value"], r["verified"], r["observed"]]
                                   for r in ic.get("rows", [])])
    ap = data.get("action_plan") or {}
    out["action_plan"] = (["Task", "Week", "Priority", "Category", "Problem", "Action", "Basis"],
                          [[r["task"], r["week"], r["priority"], r["category"], r["problem"], r["action"], r["basis"]]
                           for r in ap.get("rows", [])])
    out["_about"] = (["Field", "Value"], [["Report", m.get("kind")], ["Period", f"{m.get('period_start')} to {m.get('period_end')}"],
                                          ["Generated", m.get("generated_at")], ["Website", m.get("site")],
                                          ["Note", "Verified = Google/crawl data. Estimates = DataForSEO. AI text is labelled."]])
    return out


def to_xlsx(data: dict, path: str) -> None:
    wb = Workbook()
    wb.remove(wb.active)
    for name, (headers, rows) in datasets(data).items():
        ws = wb.create_sheet(name[:31])
        ws.append(headers)
        for r in rows:
            ws.append([v if not isinstance(v, (list, dict)) else str(v) for v in r])
        for c in ws[1]:
            c.fill, c.font = HEADER_FILL, HEADER_FONT
            c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.freeze_panes = "A2"
        if rows:
            ws.auto_filter.ref = ws.dimensions
        for i, h in enumerate(headers, 1):
            width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:300] if i - 1 < len(r) and r[i - 1] is not None])
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, width + 2), 70)
    wb.save(path)


def to_csv_zip(data: dict, path: str) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, (headers, rows) in datasets(data).items():
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(headers)
            w.writerows(rows)
            z.writestr(f"{name}.csv", "﻿" + buf.getvalue())


def dataset_csv(data: dict, name: str) -> str:
    ds = datasets(data)
    if name not in ds:
        from ..errors import NotFound
        raise NotFound(f"Dataset '{name}' not in this report. Available: {', '.join(ds)}")
    headers, rows = ds[name]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    w.writerows(rows)
    return "﻿" + buf.getvalue()
