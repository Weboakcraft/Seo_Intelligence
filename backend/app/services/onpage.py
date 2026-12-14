"""On-page optimizer for a single oakcraft.in URL: rule-based score + findings, optional Claude rewrite,
Before vs After, and conversion of chosen improvements into approval proposals."""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from ..errors import BadInput, NotFound
from ..integrations.base import is_connected
from ..models import OnPageAnalysis
from ..settings_store import assert_own_site, site_host
from . import approvals
from .content import _site_urls, quality_checks
from .live import fetch_live, page_facts
from .prompts import system_base


def score_page(f: dict, keyword: str = "", url: str = "") -> tuple[int, list[dict]]:
    findings: list[dict] = []
    pts = 0

    def chk(ok: bool, weight: int, label: str, fix: str, area: str):
        nonlocal pts
        if ok:
            pts += weight
        findings.append({"ok": ok, "weight": weight, "check": label, "fix": "" if ok else fix, "area": area})

    t, m = f.get("title") or "", f.get("meta_description") or ""
    kw = keyword.lower().strip()
    chk(30 <= len(t) <= 60, 10, f"Title length {len(t)} (30–60)", "Rewrite the title to 30–60 characters.", "Metadata")
    chk(120 <= len(m) <= 160, 8, f"Meta description length {len(m)} (120–160)", "Write a 120–155 character description.", "Metadata")
    chk(len(f.get("h1") or []) == 1, 8, f"{len(f.get('h1') or [])} H1 tag(s) (exactly 1)", "Use exactly one H1.", "Headings")
    chk(len(f.get("h2") or []) >= 2, 6, f"{len(f.get('h2') or [])} H2 subheadings (2+)", "Structure content with H2 sections.", "Headings")
    wc = f.get("word_count", 0)
    chk(wc >= 300, 10, f"{wc} words of main content (300+)", "Add useful content: specs, use cases, FAQs.", "Content")
    imgs = f.get("images") or []
    missing_alt = [i for i in imgs if not (i.get("alt") or "").strip()]
    chk(not missing_alt, 8, f"{len(imgs) - len(missing_alt)}/{len(imgs)} images have ALT text",
        "Add descriptive ALT text to every product image.", "Images")
    internal = [h for h in f.get("links") or [] if h.startswith("/") or site_host() in h]
    chk(len(internal) >= 5, 6, f"{len(internal)} internal links (5+)", "Link to related collections, products and guides.", "Internal links")
    chk(bool(f.get("canonical")), 5, "Canonical tag present", "Add a self-referencing canonical.", "Technical")
    chk("noindex" not in (f.get("meta_robots") or ""), 10, "Page is indexable", "Remove noindex if the page should rank.", "Technical")
    chk(bool(f.get("json_ld")), 7, f"{len(f.get('json_ld') or [])} structured data block(s)", "Add relevant JSON-LD (Product, FAQPage, BreadcrumbList).", "Structured data")
    path = urlparse(url).path
    chk(path == path.lower() and "_" not in path and len(url) <= 115, 4, "Clean URL", "Use short lowercase hyphenated handles for new pages.", "URL")
    if kw:
        first = " ".join((f.get("text") or "").lower().split()[:120])
        chk(kw in t.lower(), 6, f"Keyword '{kw}' in title", "Put the main keyword near the start of the title.", "Keyword placement")
        chk(any(kw in h.lower() for h in f.get("h1") or []), 5, f"Keyword in H1", "Include the keyword naturally in the H1.", "Keyword placement")
        chk(kw in m.lower(), 3, "Keyword in meta description", "Mention the keyword in the description.", "Keyword placement")
        chk(kw in first, 4, "Keyword in the first 100 words", "Answer the main query early in the copy.", "Keyword placement")
    total = sum(x["weight"] for x in findings)
    return round(pts / total * 100), findings


def analyse(db: Session, url: str, actor: str, target_keyword: str = "", use_ai: bool = True) -> OnPageAnalysis:
    assert_own_site(url)
    r = fetch_live(url, cache_bust=False)
    if r["status"] != 200 or not r["html"]:
        raise BadInput(f"Could not analyse: page returned HTTP {r['status']}.")
    f = page_facts(r["html"])
    queries = []
    if is_connected(db, "gsc"):
        from .analytics import page_queries
        try:
            queries = page_queries(db, url, limit=20)
        except Exception:
            queries = []
    kw = target_keyword or (queries[0]["query"] if queries else "")
    score, findings = score_page(f, kw, url)
    before = {"title": f["title"], "meta_description": f["meta_description"], "h1": f["h1"], "h2": f["h2"][:30],
              "h3": f["h3"][:30], "word_count": f["word_count"], "images": f["images"][:60],
              "text": f["text"][:15000], "canonical": f["canonical"], "json_ld_count": len(f["json_ld"]),
              "target_keyword": kw}
    a = OnPageAnalysis(url=url, created_by=actor, before=before, findings=findings, gsc_queries=queries,
                       score_before=score, after={})
    if use_ai and is_connected(db, "claude"):
        from ..integrations.claude import Claude
        opportunities = [q for q in queries if 4 <= q["position"] <= 30][:10]
        prompt = (f"Optimise this Oakcraft page. URL: {url}\nTarget keyword: {kw or '(pick from the queries)'}\n"
                  f"Search Console queries for this page (verified): {json.dumps(queries)}\n"
                  f"Keyword opportunities (positions 4–30): {json.dumps(opportunities)}\n"
                  f"Failed checks: {json.dumps([x for x in findings if not x['ok']])}\n"
                  f"Current page: {json.dumps({k: before[k] for k in ('title','meta_description','h1','h2','h3','text')}, ensure_ascii=False)[:20000]}\n"
                  f"Site URLs for internal links: {json.dumps(_site_urls(db)[:200])}\n"
                  'Return JSON: {"search_intent": str, "seo_title": str, "meta_description": str, "h1": str, '
                  '"suggested_headings": [{"h2": str, "h3": [str]}], "content_additions_html": str, '
                  '"improved_intro_html": str, "faqs": [{"q": str, "a": str}], "image_alts": [{"src": str, "alt": str}], '
                  '"internal_links": [{"anchor": str, "url": str, "reason": str}], "schema_json_ld": object|null, '
                  '"recommendations": [str], "keyword_opportunities": [{"query": str, "action": str}]}')
        with Claude(db) as c:
            after = c.complete_json(system_base(db), prompt, max_tokens=8000)
        valid = {u["url"].rstrip("/") for u in _site_urls(db)}
        warn = quality_checks({"internal_links": after.get("internal_links"), "seo_title": after.get("seo_title"),
                               "meta_description": after.get("meta_description"),
                               "content_html": after.get("content_additions_html")}, valid)
        sim = dict(f)
        sim.update(title=after.get("seo_title") or f["title"], meta_description=after.get("meta_description") or f["meta_description"],
                   h1=[after["h1"]] if after.get("h1") else f["h1"],
                   h2=f["h2"] + [h.get("h2") for h in after.get("suggested_headings") or []],
                   word_count=f["word_count"] + len(re.sub(r"<[^>]+>", " ", after.get("content_additions_html") or "").split()),
                   images=[{**i, "alt": i.get("alt") or next((x["alt"] for x in after.get("image_alts") or [] if x.get("src") and x["src"] in (i.get("src") or "")), "")} for i in f["images"]])
        after["score_after"], after["findings_after"] = score_page(sim, kw, url)
        after["warnings"] = warn
        a.after = after
    else:
        a.after = {"unavailable": "Claude API not connected — rule-based findings only. Connect Claude to generate improved content."}
    db.add(a)
    db.commit()
    return a


def to_proposals(db: Session, a: OnPageAnalysis, fields: list[str], actor: str) -> list[dict]:
    after = a.after or {}
    if "seo_title" not in after:
        raise BadInput("No AI improvements to turn into proposals.")
    src = f"onpage:{a.id}"
    made = []
    spec = {
        "seo_title": ("seo_title", a.before.get("title", ""), after.get("seo_title")),
        "meta_description": ("meta_description", a.before.get("meta_description", ""), after.get("meta_description")),
        "h1": ("h1", " | ".join(a.before.get("h1") or []), after.get("h1")),
        "content": ("content", a.before.get("text", "")[:6000], (after.get("improved_intro_html") or "") + (after.get("content_additions_html") or "")),
        "schema": ("schema", f"{a.before.get('json_ld_count', 0)} JSON-LD blocks",
                   json.dumps(after["schema_json_ld"], indent=2) if after.get("schema_json_ld") else ""),
    }
    for fkey in fields:
        if fkey == "image_alts":
            for im in after.get("image_alts") or []:
                if im.get("src") and im.get("alt"):
                    made.append(approvals.create_proposal(
                        db, category="images", change_type="alt_text", url=a.url, target_selector=im["src"],
                        existing_value="", proposed_value=im["alt"], reason="Image has no ALT text.",
                        seo_benefit="Image search visibility and accessibility.", source="onpage", source_ref=src,
                        created_by=actor, dedupe_key=f"{src}:alt:{im['src']}"))
            continue
        if fkey not in spec:
            raise BadInput(f"Unknown field {fkey}")
        ct, old, new = spec[fkey]
        if not new:
            continue
        made.append(approvals.create_proposal(
            db, category="on_page" if ct != "content" else "content", change_type=ct, url=a.url, existing_value=old,
            proposed_value=new, reason=f"On-page optimizer: score {a.score_before} → {after.get('score_after')} (simulated).",
            seo_benefit=f"Better alignment with '{a.before.get('target_keyword') or 'page intent'}'.",
            source="onpage", source_ref=src, created_by=actor, dedupe_key=f"{src}:{fkey}"))
    a.proposal_ids = sorted(set((a.proposal_ids or []) + [p.id for p in made]))
    db.commit()
    return [approvals.to_dict(p) for p in made]


def get(db: Session, aid: int) -> OnPageAnalysis:
    a = db.get(OnPageAnalysis, aid)
    if not a:
        raise NotFound("Analysis not found.")
    return a


def to_dict(a: OnPageAnalysis) -> dict:
    return {"id": a.id, "url": a.url, "created_at": a.created_at.isoformat() + "Z", "created_by": a.created_by,
            "before": a.before, "findings": a.findings, "after": a.after, "gsc_queries": a.gsc_queries,
            "score_before": a.score_before, "score_after": (a.after or {}).get("score_after"),
            "proposal_ids": a.proposal_ids or []}
