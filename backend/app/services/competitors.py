"""Competitor intelligence (research only — competitors are never managed sites).
All competitor metrics are third-party ESTIMATES from DataForSEO and are labelled as such."""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..errors import BadInput, Conflict, NotConnected
from ..integrations.base import is_connected
from ..models import Competitor, GapKeyword, utcnow
from ..settings_store import get_setting, site_host
from .analytics import cached
from .prompts import EVIDENCE_RULES, system_base

DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}$")
EST = "DataForSEO Labs estimate"


def clean_domain(d: str) -> str:
    d = (d or "").strip().lower()
    d = re.sub(r"^https?://", "", d).split("/")[0].removeprefix("www.")
    if not DOMAIN_RE.match(d):
        raise BadInput("Enter a domain like example.com")
    return d


def add(db: Session, domain: str, name: str = "") -> Competitor:
    d = clean_domain(domain)
    if d == site_host(db):
        raise BadInput("That is Oakcraft's own website.")
    if db.query(Competitor).filter_by(domain=d).first():
        raise Conflict("Competitor already added.")
    c = Competitor(domain=d, name=name or d)
    db.add(c)
    db.commit()
    return c


def _ranked(db: Session, domain: str, limit: int = 700) -> list[dict]:
    from ..integrations.dataforseo import DataForSEO
    loc = int(get_setting(db, "location_code") or 2356)
    lang = get_setting(db, "language_code") or "en"

    def fetch():
        with DataForSEO(db) as d:
            return d.ranked_keywords(domain, location_code=loc, language_code=lang, limit=limit)
    return cached(db, f"dfs:ranked:{domain}:{loc}:{limit}", 7 * 86400, fetch)


def refresh(db: Session, comp: Competitor, log=print) -> Competitor:
    if not is_connected(db, "dataforseo"):
        raise NotConnected("dataforseo")
    from ..integrations.dataforseo import DataForSEO
    loc = int(get_setting(db, "location_code") or 2356)
    lang = get_setting(db, "language_code") or "en"
    m: dict = {"source": EST, "fetched_at": utcnow().isoformat() + "Z"}
    with DataForSEO(db) as d:
        m["overview"] = d.domain_overview(comp.domain, location_code=loc, language_code=lang)
        try:
            m["top_pages"] = d.relevant_pages(comp.domain, location_code=loc, language_code=lang, limit=20)
        except Exception as e:
            m["top_pages_error"] = str(e)
        try:
            m["backlinks"] = d.backlinks_summary(comp.domain)
        except Exception as e:
            m["backlinks_error"] = f"Backlinks API unavailable: {e}"
    comp.metrics = m
    comp.updated_at = utcnow()
    # keyword gap: competitor ranks top 20, Oakcraft not in top 100
    theirs = _ranked(db, comp.domain)
    ours = {r["keyword"] for r in _ranked(db, site_host(db))}
    db.query(GapKeyword).filter_by(competitor_id=comp.id).delete()
    for r in theirs:
        if r.get("keyword") and r["keyword"] not in ours and (r.get("position") or 999) <= 20:
            db.add(GapKeyword(competitor_id=comp.id, keyword=r["keyword"], competitor_position=r.get("position"),
                              competitor_url=r.get("url") or "", search_volume=r.get("search_volume"),
                              keyword_difficulty=r.get("keyword_difficulty")))
    db.commit()
    log(f"Competitor {comp.domain}: {len(theirs)} ranked keywords fetched.")
    return comp


def own_overview(db: Session) -> dict | None:
    if not is_connected(db, "dataforseo"):
        return None
    from ..integrations.dataforseo import DataForSEO
    loc = int(get_setting(db, "location_code") or 2356)

    def fetch():
        with DataForSEO(db) as d:
            o = {"overview": d.domain_overview(site_host(db), location_code=loc,
                                               language_code=get_setting(db, "language_code") or "en")}
            try:
                o["backlinks"] = d.backlinks_summary(site_host(db))
            except Exception as e:
                o["backlinks_error"] = str(e)
            return o
    return cached(db, f"dfs:own_overview:{loc}", 86400, fetch)


def comparison(db: Session, ids: list[int] | None = None) -> dict:
    comps = db.query(Competitor).filter(Competitor.id.in_(ids)).all() if ids else db.query(Competitor).limit(3).all()
    comps = comps[:3]
    own = own_overview(db)
    cols = [{"domain": site_host(db), "name": "Oakcraft", "is_own": True,
             "overview": (own or {}).get("overview"), "backlinks": (own or {}).get("backlinks"),
             "source": EST if own else "DataForSEO not connected"}]
    for c in comps:
        cols.append({"domain": c.domain, "name": c.name, "is_own": False, "id": c.id,
                     "overview": (c.metrics or {}).get("overview"), "backlinks": (c.metrics or {}).get("backlinks"),
                     "top_pages": (c.metrics or {}).get("top_pages", [])[:10],
                     "source": EST if c.metrics else "Not refreshed yet", "updated_at": c.updated_at.isoformat() + "Z" if c.updated_at else None})
    overlap = keyword_overlap(db, [c.domain for c in comps]) if own is not None and comps else None
    return {"columns": cols, "overlap": overlap,
            "label": "All figures in this comparison are third-party estimates (DataForSEO). They are not Google "
                     "Analytics or Search Console data."}


def keyword_overlap(db: Session, domains: list[str]) -> dict:
    own = site_host(db)
    sets = {own: {r["keyword"]: r for r in _ranked(db, own)}}
    for d in domains:
        sets[d] = {r["keyword"]: r for r in _ranked(db, d)}
    all_kw = set().union(*[set(s) for s in sets.values()])
    rows, counts = [], {"shared": 0, "missing": 0, "weak": 0, "strong": 0, "untapped": 0, "unique": 0}
    for k in all_kw:
        pos = {d: (sets[d][k]["position"] if k in sets[d] else None) for d in sets}
        comp_pos = [pos[d] for d in domains if pos[d] is not None]
        o = pos[own]
        tags = []
        if o is not None and len(comp_pos) == len(domains):
            tags.append("shared")
        if o is None and comp_pos and len(comp_pos) == len(domains):
            tags.append("missing")
        if o is None and comp_pos:
            tags.append("untapped")
        if o is not None and comp_pos and all(o > p for p in comp_pos):
            tags.append("weak")
        if o is not None and comp_pos and all(o < p for p in comp_pos):
            tags.append("strong")
        if o is not None and not comp_pos:
            tags.append("unique")
        for t in tags:
            counts[t] += 1
        vol = next((sets[d][k].get("search_volume") for d in sets if k in sets[d]), None)
        intent = None
        rows.append({"keyword": k, "positions": pos, "volume": vol, "tags": tags, "intent": intent})
    rows.sort(key=lambda r: -(r["volume"] or 0))
    union = len(all_kw) or 1
    share = {d: round(len(sets[d]) / union * 100, 1) for d in sets}
    top_missing = [r for r in rows if "untapped" in r["tags"]][:15]
    return {"domains": [own] + domains, "counts": counts, "share_of_union": share, "rows": rows[:2000],
            "top_opportunities": top_missing, "label": "Keyword sets from DataForSEO Labs (estimates)"}


def ai_strategy(db: Session, ids: list[int] | None = None) -> dict:
    if not is_connected(db, "claude"):
        raise NotConnected("claude")
    comp = comparison(db, ids)
    gaps = db.query(GapKeyword).order_by(GapKeyword.search_volume.desc().nullslast()).limit(80).all()
    data = {"comparison": [{k: v for k, v in c.items() if k != "top_pages"} for c in comp["columns"]],
            "competitor_top_pages": {c["domain"]: c.get("top_pages", []) for c in comp["columns"] if not c["is_own"]},
            "gap_keywords": [{"keyword": g.keyword, "competitor_position": g.competitor_position, "volume_estimate": g.search_volume,
                              "competitor_url": g.competitor_url} for g in gaps]}
    from ..integrations.claude import Claude
    prompt = ("Using ONLY the data below, (1) summarise each competitor's SEO strategy and positioning, (2) list the content "
              "gaps for Oakcraft as clustered topics with target keywords and the page type to create, (3) give 8 prioritised "
              "actions to grow Oakcraft's organic visibility. " + EVIDENCE_RULES +
              '\nReturn JSON: {"competitor_strategies":[{"domain":str,"summary":str}],"content_gaps":[{"topic":str,'
              '"keywords":[str],"page_type":str,"why":str}],"actions":[{"action":str,"priority":"High|Medium|Low","basis":str}]}'
              f"\nDATA:\n{str(data)[:30000]}")
    with Claude(db) as c:
        out = c.complete_json(system_base(db), prompt, max_tokens=5000)
    out["generated_at"] = utcnow().isoformat() + "Z"
    out["label"] = "AI analysis of DataForSEO estimates"
    return out
