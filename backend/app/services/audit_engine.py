"""Turns raw crawl data into issues, scores and the Technical SEO centre data, then stores the audit."""
from __future__ import annotations

import asyncio
import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from urllib.parse import parse_qsl, urlparse

from sqlalchemy.orm import Session

from ..audit_log import record_error
from ..config import get_settings
from ..models import AuditRun, CrawledPage, Issue, PsiResult, UrlInspection, utcnow
from ..settings_store import all_settings, site_url
from . import issue_catalog as cat
from .crawler import SHOPIFY_NESTED_PRODUCT, Crawler, hamming

PROGRESS: dict[int, dict] = {}
ORG_TYPES = {"Organization", "LocalBusiness", "OnlineStore", "Corporation", "FurnitureStore", "Store", "HomeGoodsStore"}


def _norm(u: str) -> str:
    return (u or "").rstrip("/").lower()


def score_from_penalty(penalty: float) -> int:
    return max(0, min(100, round(100 * math.exp(-penalty / 80))))


def score_band(score: int | None) -> str:
    if score is None:
        return "Unknown"
    return "Excellent" if score >= 90 else "Good" if score >= 75 else "Fair" if score >= 50 else "Poor" if score >= 25 else "Critical"


def compute_scores(issues: list[dict], total_pages: int) -> dict:
    by_code: dict[str, set] = defaultdict(set)
    for i in issues:
        by_code[i["code"]].add(i["url"])
    pen_all = pen_tech = 0.0
    breakdown = []
    for code, urls in by_code.items():
        c = cat.get(code)
        cov = 1.0 if c["site_level"] else min(1.0, len(urls) / max(total_pages, 1))
        p = cat.SEVERITY_WEIGHT[c["severity"]] * (0.35 + 0.65 * cov)
        pen_all += p
        if c["category"] in cat.TECHNICAL_CATEGORIES:
            pen_tech += p
        breakdown.append({"code": code, "name": c["name"], "severity": c["severity"], "pages": len(urls),
                          "coverage": round(cov, 3), "penalty": round(p, 2)})
    breakdown.sort(key=lambda x: -x["penalty"])
    return {"health": score_from_penalty(pen_all), "technical": score_from_penalty(pen_tech), "drivers": breakdown[:15]}


# ---------------------------------------------------------------------------------------------- analysis
def analyse(crawl: dict, settings: dict) -> dict:
    pages = crawl["pages"]
    by_url = {p["url"]: p for p in pages}
    start = crawl["start_url"]
    sitemap_urls = crawl["sitemaps"]["urls"]
    thin_words = int(settings.get("thin_content_words") or 250)
    large_bytes = int(settings.get("large_image_kb") or 300) * 1024
    issues: list[dict] = []

    def add(code: str, url: str, **detail):
        issues.append({"code": code, "url": url, "detail": detail})

    def is_html_ok(p):
        return p.get("status") == 200 and "html" in (p.get("content_type") or "") and len(p.get("chain", [])) <= 1

    html_pages = [p for p in pages if is_html_ok(p)]

    def noindex(p):
        return "noindex" in (p.get("meta_robots") or "") or "noindex" in (p.get("x_robots_tag") or "")

    def canonical_target(p):
        c = p.get("canonicals") or []
        return c[0] if c else ""

    def is_self_canonical(p):
        c = canonical_target(p)
        return not c or _norm(c) == _norm(p["url"])

    indexable = [p for p in html_pages if not noindex(p) and is_self_canonical(p)]

    # ---------------- status, redirects, fetch failures
    for p in pages:
        st, chain = p.get("status"), p.get("chain") or []
        if p.get("redirect_loop"):
            add("REDIRECT_LOOP", p["url"], chain=chain)
        elif st == 0:
            add("FETCH_FAILED", p["url"], error=p.get("error", ""))
        elif 400 <= st < 500:
            add("PAGE_404", p["url"], status=st, linked_from=[], in_sitemap=p.get("in_sitemap"))
        elif st >= 500:
            add("PAGE_5XX", p["url"], status=st)
        if len(chain) > 2:
            add("REDIRECT_CHAIN", p["url"], hops=len(chain) - 1, chain=chain)
        if any(s in (302, 307) for _, s in chain[:-1]):
            add("REDIRECT_302", p["url"], chain=chain)
        if p.get("in_sitemap") and (st != 200 or len(chain) > 1):
            add("SITEMAP_BAD_URL", p["url"], status=st, final_url=p.get("final_url"))

    # ---------------- link graph checks
    redirected = {p["url"]: p.get("final_url") for p in pages if len(p.get("chain") or []) > 1}
    status_of = {p["url"]: p.get("status") for p in pages}
    linked_from: dict[str, list] = defaultdict(list)
    ext = crawl.get("external_status") or {}
    nested_total, nested_examples = 0, []
    param_links: Counter = Counter()
    for p in html_pages:
        broken, to_redirect, broken_ext = [], [], []
        for l in p.get("internal_links", []):
            t = l["url"]
            linked_from[t].append(p["url"])
            st = status_of.get(t)
            if st is not None and (st == 0 or st >= 400):
                broken.append({"url": t, "status": st, "anchor": l["anchor"]})
            elif t in redirected:
                to_redirect.append({"url": t, "final": redirected[t]})
            q = urlparse(t).query
            if q and any(k not in ("page",) for k, _ in parse_qsl(q)):
                param_links[t] += 1
        for l in p.get("external_links", []):
            e = ext.get(l["url"])
            if e and (e["status"] in (404, 410) or (e["status"] == 0 and e.get("error") in ("ConnectError",))):
                broken_ext.append({"url": l["url"], "status": e["status"]})
        if broken:
            add("BROKEN_INTERNAL_LINK", p["url"], links=_dedupe(broken)[:25], count=len(broken))
        if to_redirect:
            add("LINK_TO_REDIRECT", p["url"], links=_dedupe(to_redirect)[:25], count=len(to_redirect))
        if broken_ext:
            add("BROKEN_EXTERNAL_LINK", p["url"], links=_dedupe(broken_ext)[:25], count=len(broken_ext))
        if p.get("nested_product_links"):
            nested_total += p["nested_product_links"]
            if len(nested_examples) < 5:
                nested_examples.append(p["url"])
    for i in issues:
        if i["code"] == "PAGE_404":
            i["detail"]["linked_from"] = sorted(set(linked_from.get(i["url"], [])))[:20]
    if nested_total:
        add("NESTED_PRODUCT_LINKS", start, links=nested_total, example_pages=nested_examples)
    if param_links:
        add("URL_PARAMETERS", start, examples=[u for u, _ in param_links.most_common(15)], count=len(param_links))

    if not crawl.get("truncated"):
        for u, meta in sitemap_urls.items():
            p = by_url.get(u)
            if p and is_html_ok(p) and p.get("inlinks", 0) == 0 and _norm(u) != _norm(start):
                add("ORPHAN_PAGE", u)
    for p in html_pages:
        if p.get("depth") is not None and p["depth"] > 4:
            add("DEEP_PAGE", p["url"], depth=p["depth"])

    # ---------------- on-page (indexable, self-canonical pages only)
    titles: dict[str, list] = defaultdict(list)
    descs: dict[str, list] = defaultdict(list)
    for p in indexable:
        u, t = p["url"], (p.get("title") or "").strip()
        if len(p.get("titles") or []) > 1:
            add("TITLE_MULTIPLE", u, titles=p["titles"])
        if not t:
            add("TITLE_MISSING", u)
        else:
            titles[t.lower()].append(u)
            if len(t) > 60:
                add("TITLE_TOO_LONG", u, title=t, length=len(t))
            elif len(t) < 30:
                add("TITLE_TOO_SHORT", u, title=t, length=len(t))
        md = [d for d in (p.get("meta_descriptions") or []) if d]
        if not md:
            add("META_DESC_MISSING", u)
        else:
            descs[md[0].lower()].append(u)
            if len(md[0]) < 70 or len(md[0]) > 160:
                add("META_DESC_LENGTH", u, description=md[0], length=len(md[0]))
        h1 = p.get("h1") or []
        if not h1:
            add("H1_MISSING", u)
        else:
            if any(not h.strip() for h in h1):
                add("H1_EMPTY", u)
            if len(h1) > 1:
                add("H1_MULTIPLE", u, h1=h1[:5])
            if h1[0] and len(h1[0]) > 70:
                add("H1_TOO_LONG", u, h1=h1[0], length=len(h1[0]))
        if p.get("word_count", 0) >= 300 and not p.get("h2"):
            add("H2_MISSING", u)
        if p.get("page_type") in ("home", "product", "collection", "page", "article") and p.get("word_count", 0) < thin_words:
            add("THIN_CONTENT", u, words=p.get("word_count", 0), threshold=thin_words)
    for t, urls in titles.items():
        if len(urls) > 1:
            for u in urls:
                add("TITLE_DUPLICATE", u, title=by_url[u].get("title"), duplicates=[x for x in urls if x != u][:10])
    for d, urls in descs.items():
        if len(urls) > 1:
            for u in urls:
                add("META_DESC_DUPLICATE", u, duplicates=[x for x in urls if x != u][:10])

    # duplicate / near-duplicate content
    cand = [p for p in indexable if p.get("word_count", 0) >= 80 and p.get("simhash")]
    seen_pairs = set()
    for i, a in enumerate(cand):
        for b in cand[i + 1:]:
            same = a.get("text_hash") and a.get("text_hash") == b.get("text_hash")
            near = same or hamming(int(a["simhash"]), int(b["simhash"])) <= 3
            if near and (a["url"], b["url"]) not in seen_pairs:
                seen_pairs.add((a["url"], b["url"]))
                add("DUPLICATE_CONTENT", a["url"], similar_to=b["url"], exact=bool(same))
                add("DUPLICATE_CONTENT", b["url"], similar_to=a["url"], exact=bool(same))

    # ---------------- images
    sizes = crawl.get("image_sizes") or {}
    for p in html_pages:
        missing = [im["src"] for im in p.get("images", [])
                   if not im.get("decorative") and (not im.get("has_alt_attr") or not im.get("alt"))]
        if missing:
            add("IMG_ALT_MISSING", p["url"], images=sorted(set(missing))[:20], count=len(set(missing)))
        large = [{"src": im["src"], "kb": round(sizes[im["src"]]["bytes"] / 1024)} for im in p.get("images", [])
                 if sizes.get(im["src"], {}).get("bytes") and sizes[im["src"]]["bytes"] > large_bytes]
        if large:
            add("IMG_LARGE", p["url"], images=_dedupe(large)[:15], count=len(large))

    # ---------------- canonical / indexability
    for p in html_pages:
        u, canon = p["url"], p.get("canonicals") or []
        uniq = sorted(set(canon))
        if not uniq:
            add("CANONICAL_MISSING", u)
            continue
        if len(uniq) > 1:
            add("CANONICAL_MULTIPLE", u, canonicals=uniq)
        c = uniq[0]
        if c.startswith("http://") and u.startswith("https://"):
            add("CANONICAL_HTTP", u, canonical=c)
        if _norm(c) != _norm(u):
            tp = by_url.get(c)
            if tp is not None and (tp.get("status") != 200 or len(tp.get("chain") or []) > 1):
                add("CANONICAL_BROKEN", u, canonical=c, status=tp.get("status"))
            elif "variant=" not in u and not SHOPIFY_NESTED_PRODUCT.match(urlparse(u).path):
                add("CANONICAL_TO_OTHER", u, canonical=c)
        if noindex(p):
            add("NOINDEX_IN_SITEMAP" if p.get("in_sitemap") else "NOINDEX", u,
                meta_robots=p.get("meta_robots"), x_robots_tag=p.get("x_robots_tag"))
    blocked_in_sitemap = [u for u in crawl.get("blocked_by_robots", []) if u in sitemap_urls]
    for u in blocked_in_sitemap:
        add("BLOCKED_IN_SITEMAP", u)

    # ---------------- robots & sitemaps
    rb = crawl["robots"]
    if rb.get("status") != 200:
        add("ROBOTS_MISSING", rb["url"], status=rb.get("status"))
    else:
        if rb.get("googlebot_blocked_home"):
            add("ROBOTS_BLOCKS_ALL", rb["url"])
        if not rb.get("sitemaps"):
            add("ROBOTS_NO_SITEMAP", rb["url"])
    sm = crawl["sitemaps"]
    if not sm["urls"]:
        add("SITEMAP_MISSING", sm["roots"][0] if sm["roots"] else start, errors=sm["errors"][:5])
    for e in sm["errors"]:
        if (e.get("error") or "").startswith(("Invalid XML", "Unexpected root")):
            add("SITEMAP_INVALID", e["url"], error=e["error"])

    # ---------------- url structure
    for p in html_pages:
        path = urlparse(p["url"]).path
        if re.search(r"[A-Z]", path):
            add("URL_UPPERCASE", p["url"])
        if "_" in path:
            add("URL_UNDERSCORE", p["url"])
        if len(p["url"]) > 115:
            add("URL_TOO_LONG", p["url"], length=len(p["url"]))

    # ---------------- structured data
    for p in html_pages:
        for err in p.get("schema_errors") or []:
            add("SCHEMA_INVALID", p["url"], error=err)
        types = set(p.get("schema_types") or []) | set(p.get("microdata_types") or [])
        pt = p.get("page_type")
        if pt == "product":
            if "Product" not in types and "ProductGroup" not in types:
                add("SCHEMA_PRODUCT_MISSING", p["url"])
            else:
                problems = _product_schema_problems(p.get("schema_nodes") or [])
                if problems:
                    add("SCHEMA_PRODUCT_INCOMPLETE", p["url"], missing=problems)
        if pt in ("product", "collection") and "BreadcrumbList" not in types:
            add("SCHEMA_BREADCRUMB_MISSING", p["url"])
        if pt == "home" and not (types & ORG_TYPES):
            add("SCHEMA_ORG_MISSING", p["url"], found_types=sorted(types))

    # ---------------- https / host / mobile / rendering / speed
    hs = crawl.get("https") or {}
    if hs.get("https_ok") is False:
        add("HTTPS_ERROR", start, error=hs.get("error"))
    if hs.get("http_redirects_to_https") is False:
        add("HTTPS_NOT_ENFORCED", start.replace("https://", "http://"), status=hs.get("http_status"))
    if hs.get("alt_host_redirects") is False:
        add("HOST_NOT_CONSOLIDATED", f"https://{hs.get('alt_host')}/", status=hs.get("alt_host_status"))
    if hs.get("hsts") is False and hs.get("https_ok"):
        add("HSTS_MISSING", start)
    for p in html_pages:
        if p.get("mixed_content"):
            add("MIXED_CONTENT", p["url"], resources=p["mixed_content"][:10])
        if not p.get("viewport"):
            add("VIEWPORT_MISSING", p["url"])
        if p.get("full_word_count", 0) < 80 and p.get("scripts", 0) >= 10 and p.get("html_bytes", 0) > 50_000:
            add("JS_DEPENDENT_CONTENT", p["url"], words_in_html=p.get("full_word_count"), scripts=p.get("scripts"))
        if p.get("response_ms", 0) > 1500:
            add("SLOW_RESPONSE", p["url"], response_ms=p["response_ms"])

    # de-duplicate (code,url)
    uniq, seen = [], set()
    for i in issues:
        k = (i["code"], i["url"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(i)
    return {"issues": uniq, "technical": technical_summary(crawl, html_pages, indexable, linked_from, param_links,
                                                           nested_total, blocked_in_sitemap),
            "html_pages": len(html_pages), "indexable_pages": len(indexable)}


def _dedupe(items: list[dict]) -> list[dict]:
    out, seen = [], set()
    for it in items:
        k = tuple(sorted((k, str(v)) for k, v in it.items()))
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def _product_schema_problems(nodes: list[dict]) -> list[str]:
    prods = [n for n in nodes if n.get("@type") in ("Product", "ProductGroup") or
             (isinstance(n.get("@type"), list) and "Product" in n["@type"])]
    if not prods:
        return []
    n = prods[0]
    missing = []
    if not n.get("name"):
        missing.append("name")
    if not n.get("image"):
        missing.append("image")
    offers = n.get("offers")
    if not offers and isinstance(n.get("hasVariant"), list) and n["hasVariant"]:
        first = n["hasVariant"][0]
        offers = first.get("offers") if isinstance(first, dict) else None
    if not offers:
        missing.append("offers")
    else:
        o = offers[0] if isinstance(offers, list) and offers else offers
        if isinstance(o, dict):
            if not (o.get("price") or o.get("lowPrice")):
                missing.append("offers.price")
            if not o.get("priceCurrency"):
                missing.append("offers.priceCurrency")
            if not o.get("availability"):
                missing.append("offers.availability")
    if not n.get("brand"):
        missing.append("brand")
    return missing


def technical_summary(crawl, html_pages, indexable, linked_from, param_links, nested_total, blocked_in_sitemap) -> dict:
    pages = crawl["pages"]
    status_dist = Counter(str(p.get("status")) for p in pages)
    depth_dist = Counter(str(p.get("depth")) if p.get("depth") is not None else "unlinked" for p in html_pages)
    inl = sorted(((p["url"], p.get("inlinks", 0)) for p in html_pages), key=lambda x: -x[1])
    canon = Counter()
    for p in html_pages:
        c = p.get("canonicals") or []
        if not c:
            canon["missing"] += 1
        elif len(set(c)) > 1:
            canon["multiple"] += 1
        elif _norm(c[0]) == _norm(p["url"]):
            canon["self"] += 1
        else:
            canon["other"] += 1
    redirects = [{"url": p["url"], "final_url": p.get("final_url"), "hops": len(p.get("chain") or []) - 1,
                  "chain": p.get("chain")} for p in pages if len(p.get("chain") or []) > 1]
    # duplicate URL detection
    groups: dict[str, list] = defaultdict(list)
    for p in pages:
        pr = urlparse(p["url"])
        groups[(pr.path.rstrip("/").lower() or "/")].append(p["url"])
    dup_urls = [{"path": k, "variants": v} for k, v in groups.items() if len(v) > 1][:100]
    pagination = [{"url": p["url"], "canonical": (p.get("canonicals") or [""])[0],
                   "indexable": not ("noindex" in (p.get("meta_robots") or "")), "rel_next": p.get("rel_next"),
                   "rel_prev": p.get("rel_prev")} for p in html_pages if "page=" in urlparse(p["url"]).query][:100]
    schema_cov: dict[str, Counter] = defaultdict(Counter)
    for p in html_pages:
        for t in set(p.get("schema_types") or []) | set(p.get("microdata_types") or []):
            schema_cov[p.get("page_type", "other")][t] += 1
    types = Counter(p.get("page_type", "other") for p in html_pages)
    recs = []
    if nested_total:
        recs.append(f"{nested_total} internal links point to /collections/…/products/… URLs. Link product cards to "
                    f"/products/… to stop Google crawling canonical duplicates.")
    if param_links:
        recs.append(f"{len(param_links)} parameter URLs are linked internally. Keep filter/sort links out of crawlable "
                    f"HTML or ensure they stay blocked by robots.txt.")
    if redirects:
        recs.append(f"{len(redirects)} crawled URLs redirect. Update internal links to point to final URLs.")
    bad = sum(1 for p in pages if p.get("in_sitemap") and (p.get("status") != 200 or len(p.get("chain") or []) > 1))
    if bad:
        recs.append(f"{bad} sitemap URLs are not final 200 pages. Unpublish removed products from the Online Store channel.")
    if blocked_in_sitemap:
        recs.append(f"{len(blocked_in_sitemap)} sitemap URLs are blocked by robots.txt.")
    deep = sum(1 for p in html_pages if (p.get("depth") or 0) > 4)
    if deep:
        recs.append(f"{deep} pages are more than 4 clicks deep. Add links from collections or the home page.")
    if not recs:
        recs.append("No crawl-budget waste detected in this crawl.")
    js = sum(1 for p in html_pages if p.get("full_word_count", 0) < 80 and p.get("scripts", 0) >= 10)
    return {
        "robots": {k: crawl["robots"].get(k) for k in ("url", "status", "content", "sitemaps", "disallow_count",
                                                        "googlebot_blocked_home", "error")},
        "sitemaps": {"files": crawl["sitemaps"]["sitemaps"], "url_count": len(crawl["sitemaps"]["urls"]),
                     "errors": crawl["sitemaps"]["errors"], "not_crawled": max(0, len(crawl["sitemaps"]["urls"]) -
                                                                                sum(1 for p in pages if p.get("in_sitemap")))},
        "https": crawl.get("https"), "status_codes": dict(status_dist), "depth": dict(depth_dist),
        "canonicals": dict(canon), "redirects": redirects[:200], "duplicate_urls": dup_urls,
        "nested_product_links": nested_total, "parameter_links": len(param_links), "pagination": pagination,
        "schema_coverage": {k: dict(v) for k, v in schema_cov.items()}, "page_types": dict(types),
        "top_linked": [{"url": u, "inlinks": n} for u, n in inl[:20]],
        "weakly_linked": [{"url": u, "inlinks": n} for u, n in inl if n <= 1][:50],
        "viewport_coverage": {"with": sum(1 for p in html_pages if p.get("viewport")), "total": len(html_pages)},
        "js_rendering_suspects": js, "crawl_budget_recommendations": recs,
        "blocked_by_robots": len(crawl.get("blocked_by_robots", [])), "truncated": crawl.get("truncated"),
        "indexable_pages": len(indexable), "html_pages": len(html_pages),
    }


# ---------------------------------------------------------------------------------------------- PSI & URL inspection
def pick_template_urls(crawl: dict, configured: list[str]) -> list[str]:
    if configured:
        return configured[:6]
    out = [crawl["start_url"]]
    for t in ("collection", "product", "article", "page"):
        for p in crawl["pages"]:
            if p.get("page_type") == t and p.get("status") == 200 and len(p.get("chain") or []) <= 1:
                out.append(p["url"])
                break
    return out


def psi_issues(results: list[dict]) -> list[dict]:
    issues = []
    for r in results:
        if r["strategy"] != "mobile":
            continue
        f = (r.get("field") or {}).get("page") or {}
        lab = r.get("lab") or {}
        lcp = (f.get("lcp_ms") or {}).get("p75")
        if (lcp and lcp > 4000) or (not lcp and lab.get("lcp_ms", 0) > 4000):
            issues.append({"code": "CWV_LCP_POOR", "url": r["url"], "detail": {"field_p75_ms": lcp, "lab_ms": lab.get("lcp_ms"),
                                                                                 "source": "field" if lcp else "lab"}})
        inp = (f.get("inp_ms") or {}).get("p75")
        if inp and inp > 500:
            issues.append({"code": "CWV_INP_POOR", "url": r["url"], "detail": {"field_p75_ms": inp}})
        cls = (f.get("cls") or {}).get("p75")
        if (cls is not None and cls > 0.25) or (cls is None and lab.get("cls", 0) > 0.25):
            issues.append({"code": "CWV_CLS_POOR", "url": r["url"], "detail": {"field_p75": cls, "lab": lab.get("cls")}})
        if r.get("performance") is not None and r["performance"] < 50:
            issues.append({"code": "PERF_SCORE_LOW", "url": r["url"], "detail": {
                "score": r["performance"], "failing": [a["title"] for a in r.get("failing_audits", [])
                                                       if a["category"] == "performance"][:8]}})
    return issues


def run_psi(db: Session, urls: list[str], log) -> list[dict]:
    from ..integrations.base import is_connected
    from ..integrations.pagespeed import PageSpeed
    if not is_connected(db, "pagespeed"):
        log("PageSpeed Insights not connected — speed and Core Web Vitals skipped.")
        return []
    results = []
    with PageSpeed(db) as psi:
        for i, u in enumerate(urls):
            for strategy in (("mobile", "desktop") if i == 0 else ("mobile",)):
                try:
                    r = psi.run(u, strategy)
                    r["strategy"] = strategy
                    r["url"] = u
                    results.append(r)
                    db.add(PsiResult(url=u, strategy=strategy, performance=r["performance"], seo=r["seo"],
                                     accessibility=r["accessibility"], best_practices=r["best_practices"],
                                     lab=r["lab"], field_data=r["field"], failing_audits=r["failing_audits"]))
                    db.commit()
                except Exception as e:
                    log(f"PageSpeed failed for {u} ({strategy}): {e}")
    return results


def run_inspections(db: Session, crawl: dict, sample: int, log) -> tuple[list[dict], list[dict]]:
    from ..integrations.base import is_connected
    from ..integrations.google import SearchConsole
    if not is_connected(db, "gsc") or sample <= 0:
        log("Search Console not connected — index status (URL Inspection) skipped.")
        return [], []
    pages = [p for p in crawl["pages"] if p.get("status") == 200 and len(p.get("chain") or []) <= 1]
    order = {"home": 0, "collection": 1, "product": 2, "page": 3, "article": 4}
    pages.sort(key=lambda p: (order.get(p.get("page_type"), 9), not p.get("in_sitemap")))
    out, issues = [], []
    with SearchConsole(db) as gsc:
        for p in pages[:sample]:
            try:
                r = gsc.inspect(p["url"])
            except Exception as e:
                log(f"URL Inspection failed for {p['url']}: {e}")
                break
            db.add(UrlInspection(url=p["url"], verdict=r["verdict"], coverage_state=r["coverage_state"],
                                 indexing_state=r["indexing_state"], google_canonical=r["google_canonical"] or "",
                                 user_canonical=r["user_canonical"] or "", last_crawl_time=r["last_crawl_time"] or "",
                                 raw=r["raw"]))
            out.append({"url": p["url"], **{k: v for k, v in r.items() if k != "raw"}})
            if r["verdict"] and r["verdict"] != "PASS":
                issues.append({"code": "NOT_INDEXED", "url": p["url"], "detail": {"verdict": r["verdict"],
                                                                                   "coverage_state": r["coverage_state"]}})
            gc, uc = r.get("google_canonical"), r.get("user_canonical")
            if gc and uc and _norm(gc) != _norm(uc):
                issues.append({"code": "GOOGLE_CANONICAL_MISMATCH", "url": p["url"],
                               "detail": {"google_canonical": gc, "user_canonical": uc}})
        db.commit()
    return out, issues


# ---------------------------------------------------------------------------------------------- orchestration
def _compact_page(p: dict) -> dict:
    keep = ("titles", "meta_descriptions", "meta_robots", "x_robots_tag", "canonicals", "h2", "h3", "schema_types",
            "microdata_types", "viewport", "lang", "phones", "emails", "text_sample", "chain", "error",
            "full_word_count", "html_bytes", "scripts", "mixed_content", "og", "content_type")
    d = {k: p.get(k) for k in keep if k in p}
    d["images_total"] = len(p.get("images", []))
    d["images_missing_alt"] = sum(1 for i in p.get("images", []) if not i.get("alt") and not i.get("decorative"))
    d["internal_links"] = sorted({l["url"] for l in p.get("internal_links", [])})[:300]
    d["internal_link_anchors"] = [{"url": l["url"], "anchor": l["anchor"]} for l in p.get("internal_links", [])][:150]
    d["external_links_count"] = len(p.get("external_links", []))
    return d


def run_audit(db: Session, *, trigger: str = "manual", log=print, max_pages: int | None = None) -> AuditRun:
    s = get_settings()
    cfg = all_settings(db)
    start = site_url(db)
    run = AuditRun(site_url=start, trigger=trigger, status="running")
    db.add(run)
    db.commit()
    PROGRESS[run.id] = {"crawled": 0, "max": max_pages or cfg.get("crawl_max_pages") or s.crawl_max_pages, "stage": "crawling"}

    def progress(n, mx):
        PROGRESS[run.id].update(crawled=n, max=mx)

    try:
        crawler = Crawler(start, max_pages=PROGRESS[run.id]["max"], concurrency=s.crawl_concurrency,
                          user_agent=s.user_agent, check_external=bool(cfg.get("check_external_links", True)),
                          check_images=bool(cfg.get("check_image_sizes", True)), progress=progress)
        crawl = asyncio.run(crawler.run())
        log(f"Crawled {len(crawl['pages'])} URLs in {crawl['duration_s']}s (truncated={crawl['truncated']}).")
        PROGRESS[run.id]["stage"] = "analysing"
        result = analyse(crawl, cfg)
        issues = result["issues"]

        PROGRESS[run.id]["stage"] = "pagespeed"
        psi = run_psi(db, pick_template_urls(crawl, cfg.get("psi_template_urls") or []), log)
        issues += psi_issues(psi)
        PROGRESS[run.id]["stage"] = "index status"
        inspections, insp_issues = run_inspections(db, crawl, int(cfg.get("url_inspection_sample") or 0), log)
        issues += insp_issues

        html_total = max(result["html_pages"], 1)
        scores = compute_scores(issues, html_total)
        mobile_perf = next((r["performance"] for r in psi if r["strategy"] == "mobile" and r["url"] == crawl["start_url"]
                            and r.get("performance") is not None), None)
        overall = round(0.8 * scores["health"] + 0.2 * mobile_perf) if mobile_perf is not None else scores["health"]

        # persist pages
        for p in crawl["pages"]:
            db.add(CrawledPage(audit_id=run.id, url=p["url"][:1000], final_url=(p.get("final_url") or "")[:1000],
                               status_code=p.get("status") or 0, depth=p.get("depth"), title=p.get("title", "") or "",
                               meta_description=((p.get("meta_descriptions") or [""])[0] or ""),
                               h1=p.get("h1") or [], canonical=((p.get("canonicals") or [""])[0] or "")[:1000],
                               indexable=not ("noindex" in (p.get("meta_robots") or "")),
                               in_sitemap=bool(p.get("in_sitemap")), word_count=p.get("word_count", 0),
                               inlinks=p.get("inlinks", 0), response_ms=p.get("response_ms", 0),
                               page_type=p.get("page_type", "other"), data=_compact_page(p)))
        # persist issues
        sev_count, cat_count = Counter(), defaultdict(Counter)
        code_pages: dict[str, set] = defaultdict(set)
        for i in issues:
            code_pages[i["code"]].add(i["url"])
        for i in issues:
            c = cat.get(i["code"])
            cov = 1.0 if c["site_level"] else len(code_pages[i["code"]]) / html_total
            db.add(Issue(audit_id=run.id, code=i["code"], category=c["category"], name=c["name"],
                         severity=c["severity"], priority=cat.priority_for(c["severity"], cov), url=i["url"][:1000],
                         description=c["description"], detail=i["detail"]))
            sev_count[c["severity"]] += 1
            cat_count[c["category"]][c["severity"]] += 1
        run.pages_crawled = len(crawl["pages"])
        run.health_score = scores["health"]
        run.technical_score = scores["technical"]
        run.overall_score = overall
        run.summary = {
            "issues_total": len(issues), "by_severity": dict(sev_count),
            "by_category": {k: dict(v) for k, v in cat_count.items()},
            "score_drivers": scores["drivers"], "score_band": score_band(overall),
            "html_pages": result["html_pages"], "indexable_pages": result["indexable_pages"],
            "duration_s": crawl["duration_s"], "truncated": crawl["truncated"], "max_pages": crawl["max_pages"],
            "pagespeed": [{k: r.get(k) for k in ("url", "strategy", "performance", "seo", "accessibility",
                                                  "best_practices", "lab", "field")} for r in psi],
            "mobile_performance": mobile_perf,
            "url_inspection": {"inspected": len(inspections),
                               "indexed": sum(1 for x in inspections if x.get("verdict") == "PASS"),
                               "results": inspections[:100]},
            "data_sources": {"crawler": True, "pagespeed": bool(psi), "gsc_url_inspection": bool(inspections)},
            "score_formula": "Health = 100·e^(−penalty/80); penalty per issue type = severity weight "
                             "(critical 12, high 6, medium 3, low 1) × (0.35 + 0.65 × share of pages affected). "
                             "Overall = 80% health + 20% PageSpeed mobile performance (home page) when available.",
        }
        run.technical = result["technical"]
        run.status = "completed"
        run.finished_at = utcnow()
        db.commit()
        log(f"Audit {run.id}: {len(issues)} issues, health {scores['health']}, technical {scores['technical']}, overall {overall}.")
        return run
    except Exception as e:
        db.rollback()
        run.status = "failed"
        run.error = f"{e.__class__.__name__}: {e}"
        run.finished_at = utcnow()
        db.commit()
        record_error("audit", e)
        raise
    finally:
        PROGRESS.pop(run.id, None)


def latest_audit(db: Session) -> AuditRun | None:
    return db.query(AuditRun).filter(AuditRun.status == "completed").order_by(AuditRun.id.desc()).first()
