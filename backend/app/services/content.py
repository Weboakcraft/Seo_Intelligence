"""AI Content Studio. Everything is saved as a versioned draft; publishing goes through the Approval Centre."""
from __future__ import annotations

import difflib
import json
import re

from sqlalchemy.orm import Session

from ..errors import BadInput, Conflict, NotConnected, NotFound
from ..integrations.base import is_connected
from ..models import ContentPiece, ContentVersion, CrawledPage, utcnow
from ..settings_store import assert_own_site, get_setting, site_url
from . import approvals
from .audit_engine import latest_audit
from .prompts import system_base

CONTENT_TYPES = {
    "blog": "an SEO blog article (1,200–1,800 words)",
    "buying_guide": "a product buying guide (1,200–1,800 words) with a comparison table",
    "product_description": "a product description (250–450 words) with a specifications list",
    "category_description": "a collection/category description (150–300 words above the grid + 300–500 words of "
                            "supporting content below it)",
    "landing_page": "landing page copy (600–1,000 words) with sections and calls to action",
    "local_page": "local SEO landing page copy for one city (600–900 words) with genuinely local, verifiable information only",
    "faq": "an FAQ block of 6–10 questions and answers",
    "meta": "an SEO title and meta description only",
    "alt_text": "image ALT texts only",
    "internal_links": "internal linking recommendations only",
}
OUTPUT_SPEC = ('Return JSON with these keys: "target_keyword", "secondary_keywords" (list), "search_intent", "seo_title" '
               '(50–60 chars), "meta_description" (120–155 chars), "slug", "h1", "outline" (list of {"h2", "h3": [..]}), '
               '"content_html" (semantic HTML using h2/h3/p/ul/table — no h1), "faqs" (list of {"q","a"}), '
               '"internal_links" (list of {"anchor","url","reason"} — ONLY URLs from the provided site URL list), '
               '"image_suggestions" (list of {"description","alt_text","placement"}), "schema_recommendations" '
               '(list of {"type","reason"}), "notes_for_editor" (list: facts to check, [NEEDS FACT] items).')
BLOCKED_CLAIMS = [r"\bbifma\b", r"\biso\s*9001\b", r"\biso\s*45001\b", r"greenguard", r"50,?000\+?",
                  r"\b[2-9]\s*-?\s*years?\s+warranty\b", r"\bcertified\b"]


def _site_urls(db: Session, limit: int = 400) -> list[dict]:
    a = latest_audit(db)
    if not a:
        return []
    rows = db.query(CrawledPage.url, CrawledPage.title, CrawledPage.page_type).filter(
        CrawledPage.audit_id == a.id, CrawledPage.status_code == 200, CrawledPage.indexable.is_(True)).limit(limit).all()
    return [{"url": u, "title": t, "type": pt} for u, t, pt in rows]


def quality_checks(out: dict, valid_urls: set[str]) -> list[str]:
    w = []
    html = out.get("content_html") or ""
    text = re.sub(r"<[^>]+>", " ", html)
    words = re.findall(r"\w+", text.lower())
    kw = (out.get("target_keyword") or "").lower().strip()
    if kw and words:
        n = len(re.findall(re.escape(kw), " ".join(words)))
        density = n * len(kw.split()) / len(words) * 100
        if density > 2.5:
            w.append(f"Possible keyword stuffing: '{kw}' is {density:.1f}% of the words (keep under 2.5%).")
    t, m = out.get("seo_title") or "", out.get("meta_description") or ""
    if t and not 30 <= len(t) <= 60:
        w.append(f"SEO title is {len(t)} characters (target 30–60).")
    if m and not 70 <= len(m) <= 160:
        w.append(f"Meta description is {len(m)} characters (target 120–155).")
    blob = json.dumps(out, ensure_ascii=False).lower()
    for pat in BLOCKED_CLAIMS:
        if re.search(pat, blob):
            w.append(f"Contains an unconfirmed claim matching '{pat}'. Remove it or confirm it in Settings → Brand facts.")
    if "[needs fact]" in blob:
        w.append("Contains [NEEDS FACT] placeholders — fill them in before requesting approval.")
    links = out.get("internal_links") or []
    bad = [l for l in links if (l.get("url") or "").rstrip("/") not in valid_urls]
    if bad and valid_urls:
        out["internal_links"] = [l for l in links if l not in bad]
        w.append(f"Removed {len(bad)} suggested internal link(s) that do not exist on the site.")
    elif not valid_urls:
        w.append("No site crawl yet — internal link suggestions could not be checked against real URLs.")
    return w


def _call(db: Session, instruction: str) -> dict:
    if not is_connected(db, "claude"):
        raise NotConnected("claude")
    from ..integrations.claude import Claude
    urls = _site_urls(db)
    prompt = (instruction + "\n\nOakcraft site URLs you may link to (from the latest crawl):\n" +
              json.dumps(urls[:250], ensure_ascii=False) + "\n\n" + OUTPUT_SPEC)
    with Claude(db) as c:
        out = c.complete_json(system_base(db), prompt, max_tokens=12000)
    return out


def generate(db: Session, *, content_type: str, topic: str, primary_keyword: str = "", secondary: list[str] | None = None,
             audience: str = "", notes: str = "", actor: str) -> ContentPiece:
    if content_type not in CONTENT_TYPES:
        raise BadInput(f"Unknown content type. Choose one of: {', '.join(CONTENT_TYPES)}")
    if not topic.strip():
        raise BadInput("Topic is required.")
    instr = (f"Write {CONTENT_TYPES[content_type]} for Oakcraft on: '{topic}'.\n"
             f"Primary keyword: {primary_keyword or '(choose the best one for the topic)'}\n"
             f"Secondary keywords: {', '.join(secondary or []) or '(choose 3–6)'}\n"
             f"Audience: {audience or 'Indian buyers — offices, procurement teams, home-office users'}\n"
             f"Editor notes: {notes or '-'}\n"
             "Structure for search intent; answer the main question in the first 60 words; add an FAQ section; "
             "use only facts given to you.")
    out = _call(db, instr)
    valid = {u["url"].rstrip("/") for u in _site_urls(db)}
    warnings = quality_checks(out, valid)
    piece = ContentPiece(content_type=content_type, topic=topic.strip(), primary_keyword=out.get("target_keyword") or primary_keyword,
                         output=out, warnings=warnings, created_by=actor, current_version=1)
    db.add(piece)
    db.flush()
    db.add(ContentVersion(content_id=piece.id, version=1, action="generate", instructions=instr[:4000], output=out,
                          warnings=warnings, created_by=actor))
    db.commit()
    return piece


def get(db: Session, cid: int) -> ContentPiece:
    p = db.get(ContentPiece, cid)
    if not p:
        raise NotFound("Content not found.")
    return p


def _new_version(db: Session, piece: ContentPiece, out: dict, action: str, instructions: str, actor: str) -> ContentPiece:
    if piece.status in ("approval_requested", "approved"):
        piece.status = "draft"  # changing content invalidates a pending/approved request; proposals are versioned too
    valid = {u["url"].rstrip("/") for u in _site_urls(db)}
    warnings = quality_checks(out, valid)
    piece.current_version += 1
    piece.output, piece.warnings = out, warnings
    db.add(ContentVersion(content_id=piece.id, version=piece.current_version, action=action,
                          instructions=instructions[:4000], output=out, warnings=warnings, created_by=actor))
    db.commit()
    return piece


def rewrite(db: Session, piece: ContentPiece, instructions: str, actor: str) -> ContentPiece:
    out = _call(db, f"Rewrite this Oakcraft draft following the editor's instructions: {instructions}\n\n"
                    f"Current draft JSON:\n{json.dumps(piece.output, ensure_ascii=False)[:30000]}")
    return _new_version(db, piece, out, "rewrite", instructions, actor)


def save_edit(db: Session, piece: ContentPiece, output: dict, actor: str, note: str = "") -> ContentPiece:
    if not isinstance(output, dict) or not output:
        raise BadInput("Edited content is empty.")
    return _new_version(db, piece, output, "edit", note or "manual edit", actor)


def improve_existing(db: Session, url: str, instructions: str, actor: str) -> ContentPiece:
    assert_own_site(url)
    from .live import fetch_live, page_facts
    r = fetch_live(url)
    if r["status"] != 200:
        raise BadInput(f"Page returned HTTP {r['status']}.")
    f = page_facts(r["html"])
    current = {"title": f["title"], "meta_description": f["meta_description"], "h1": f["h1"], "h2": f["h2"],
               "h3": f["h3"], "text": f["text"][:12000]}
    out = _call(db, f"Improve the existing content of {url} for SEO and usefulness. Keep every true fact, remove fluff, "
                    f"fix structure, and keep the same product/topic. Instructions: {instructions or '-'}\n"
                    f"Current page:\n{json.dumps(current, ensure_ascii=False)}")
    out["_existing"] = current
    valid = {u["url"].rstrip("/") for u in _site_urls(db)}
    warnings = quality_checks(out, valid)
    piece = ContentPiece(content_type="improve_existing", topic=f["h1"][0] if f["h1"] else url, source_url=url,
                         primary_keyword=out.get("target_keyword") or "", output=out, warnings=warnings, created_by=actor)
    db.add(piece)
    db.flush()
    db.add(ContentVersion(content_id=piece.id, version=1, action="improve", instructions=instructions[:4000],
                          output=out, warnings=warnings, created_by=actor))
    db.commit()
    return piece


def compare(db: Session, piece: ContentPiece, v1: int, v2: int) -> dict:
    a = db.query(ContentVersion).filter_by(content_id=piece.id, version=v1).first()
    b = db.query(ContentVersion).filter_by(content_id=piece.id, version=v2).first()
    if not a or not b:
        raise NotFound("Version not found.")
    fields = {}
    for k in sorted(set(a.output) | set(b.output)):
        if k.startswith("_"):
            continue
        va, vb = a.output.get(k), b.output.get(k)
        if va != vb:
            fields[k] = {"from": va, "to": vb}
    split = lambda h: re.sub(r"(</(p|h2|h3|li|tr)>)", r"\1\n", h or "").splitlines()
    diff = list(difflib.unified_diff(split(a.output.get("content_html")), split(b.output.get("content_html")),
                                     f"v{v1}", f"v{v2}", lineterm="", n=1))
    return {"from": v1, "to": v2, "changed_fields": fields, "content_diff": diff[:800]}


def request_approval(db: Session, piece: ContentPiece, actor: str, target_url: str = "") -> list[dict]:
    if piece.warnings and any("[NEEDS FACT]" in w or "unconfirmed claim" in w for w in piece.warnings):
        raise Conflict("Resolve the [NEEDS FACT] placeholders and unconfirmed claims before requesting approval.")
    out = piece.output
    url = target_url or piece.source_url
    if not url:
        slug = re.sub(r"[^a-z0-9-]+", "-", (out.get("slug") or piece.topic).lower()).strip("-")[:80]
        url = f"{site_url(db)}blogs/buying-guides/{slug}"
    assert_own_site(url)
    made = []
    src = f"content:{piece.id}:v{piece.current_version}"
    existing = out.get("_existing") or {}
    if out.get("content_html"):
        faq = "".join(f"<h3>{f.get('q')}</h3><p>{f.get('a')}</p>" for f in out.get("faqs") or [])
        body = out["content_html"] + (f"<h2>FAQs</h2>{faq}" if faq else "")
        made.append(approvals.create_proposal(
            db, category="content", change_type="content", url=url, existing_value=existing.get("text", "")[:20000] or "(new page)",
            proposed_value=body, reason=f"Content Studio draft #{piece.id} v{piece.current_version}: {piece.topic}",
            seo_benefit=f"Targets '{out.get('target_keyword', '')}' with structured, intent-matched content.",
            priority="Medium", source="content", source_ref=src, author="ai", created_by=actor,
            dedupe_key=f"{src}:content"))
    if out.get("seo_title"):
        made.append(approvals.create_proposal(
            db, category="on_page", change_type="seo_title", url=url, existing_value=existing.get("title", ""),
            proposed_value=out["seo_title"], reason="Title from Content Studio draft.", seo_benefit="Keyword-led title.",
            source="content", source_ref=src, author="ai", created_by=actor, dedupe_key=f"{src}:title"))
    if out.get("meta_description"):
        made.append(approvals.create_proposal(
            db, category="on_page", change_type="meta_description", url=url,
            existing_value=existing.get("meta_description", ""), proposed_value=out["meta_description"],
            reason="Meta description from Content Studio draft.", seo_benefit="Clear snippet with a call to action.",
            source="content", source_ref=src, author="ai", created_by=actor, dedupe_key=f"{src}:meta"))
    piece.status = "approval_requested"
    piece.proposal_id = made[0].id if made else None
    db.commit()
    return [approvals.to_dict(p) for p in made]


def to_markdown(piece: ContentPiece) -> str:
    o = piece.output
    md = [f"# {o.get('h1') or piece.topic}", "",
          f"- **Target keyword:** {o.get('target_keyword', '')}",
          f"- **Secondary keywords:** {', '.join(o.get('secondary_keywords') or [])}",
          f"- **Search intent:** {o.get('search_intent', '')}", f"- **SEO title:** {o.get('seo_title', '')}",
          f"- **Meta description:** {o.get('meta_description', '')}", f"- **Slug:** {o.get('slug', '')}",
          f"- **Status:** DRAFT v{piece.current_version} — not published", "", "## Outline"]
    for s in o.get("outline") or []:
        md.append(f"- {s.get('h2')}")
        md += [f"  - {h}" for h in s.get("h3") or []]
    text = re.sub(r"<h2>(.*?)</h2>", r"\n## \1\n", o.get("content_html") or "")
    text = re.sub(r"<h3>(.*?)</h3>", r"\n### \1\n", text)
    text = re.sub(r"<li>(.*?)</li>", r"- \1\n", text)
    text = re.sub(r"<[^>]+>", "\n", text)
    md += ["", "## Content", re.sub(r"\n{3,}", "\n\n", text).strip(), "", "## FAQs"]
    for f in o.get("faqs") or []:
        md += [f"**{f.get('q')}**", f.get("a", ""), ""]
    md.append("## Internal links")
    md += [f"- [{l.get('anchor')}]({l.get('url')}) — {l.get('reason', '')}" for l in o.get("internal_links") or []]
    md.append("\n## Image suggestions")
    md += [f"- {i.get('description')} — ALT: \"{i.get('alt_text')}\" ({i.get('placement', '')})" for i in o.get("image_suggestions") or []]
    md.append("\n## Schema recommendations")
    md += [f"- {s.get('type')}: {s.get('reason')}" for s in o.get("schema_recommendations") or []]
    if piece.warnings:
        md.append("\n## Quality warnings")
        md += [f"- {w}" for w in piece.warnings]
    return "\n".join(md)


def to_dict(piece: ContentPiece, with_versions: bool = False, db: Session | None = None) -> dict:
    d = {c: getattr(piece, c) for c in ("id", "content_type", "topic", "primary_keyword", "output", "warnings",
                                       "status", "created_by", "current_version", "source_url", "proposal_id")}
    d["created_at"] = piece.created_at.isoformat() + "Z"
    if with_versions and db is not None:
        d["versions"] = [{"version": v.version, "action": v.action, "created_by": v.created_by,
                          "created_at": v.created_at.isoformat() + "Z", "instructions": v.instructions[:300]}
                         for v in db.query(ContentVersion).filter_by(content_id=piece.id).order_by(ContentVersion.version)]
    return d
