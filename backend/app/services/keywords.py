"""Keyword research engine. Metrics come only from connected providers and are labelled; AI-suggested
keywords carry no metrics until a provider fills them."""
from __future__ import annotations

import math
import re
from datetime import timedelta

from sqlalchemy.orm import Session

from ..errors import BadInput, Conflict, NotConnected
from ..integrations.base import is_connected
from ..models import CrawledPage, Keyword, utcnow
from ..settings_store import get_setting
from .audit_engine import latest_audit
from .prompts import system_base

INTENT_WEIGHT = {"transactional": 1.0, "commercial": 0.9, "informational": 0.55, "navigational": 0.35}
BUYER_WORDS = ("buy", "price", "manufacturer", "supplier", "wholesale", "dealer", "near me", "shop", "online",
               "bulk", "cost", "best", "cheap", "under ", "rate", "showroom", "factory")
PRODUCT_WORDS = ("chair", "sofa", "recliner", "table", "workstation", "desk", "stool", "furniture", "bookshelf", "cabinet")
VOLUME_SOURCE = "Google Ads search volume via DataForSEO (estimate, 12-month average)"
KD_SOURCE = "DataForSEO Labs keyword difficulty (estimate)"


def flags(kw: Keyword, cities: list[str]) -> list[str]:
    k = kw.keyword.lower()
    out = []
    if kw.intent in ("commercial",):
        out.append("commercial")
    if kw.intent == "transactional":
        out.append("transactional")
    if kw.intent == "informational":
        out.append("informational")
    if len(k.split()) >= 4:
        out.append("long_tail")
    if any(c.lower() in k for c in cities) or "near me" in k:
        out.append("local")
    if any(w in k for w in PRODUCT_WORDS):
        out.append("product")
    if kw.intent in ("transactional", "commercial") or any(w in k for w in BUYER_WORDS):
        out.append("buyer_intent")
    if kw.source == "competitor_gap":
        out.append("competitor")
    if (kw.keyword_difficulty is not None and kw.keyword_difficulty < 30) or (kw.competition or "").upper() == "LOW":
        out.append("low_competition")
    return out


def opportunity(kw: Keyword) -> tuple[int | None, bool, dict]:
    parts, weights = {}, {}
    if kw.search_volume is not None:
        parts["volume"] = min(1.0, math.log10(kw.search_volume + 1) / 4)
        weights["volume"] = 0.35
    if kw.keyword_difficulty is not None:
        parts["difficulty"] = 1 - kw.keyword_difficulty / 100
        weights["difficulty"] = 0.25
    if kw.intent in INTENT_WEIGHT:
        parts["intent"] = INTENT_WEIGHT[kw.intent]
        weights["intent"] = 0.2
    pos = kw.gsc_position or kw.serp_position
    parts["position"] = (0.45 if pos is None else 0.2 if pos <= 3 else 0.8 if pos <= 10 else 1.0 if pos <= 20
                         else 0.6 if pos <= 50 else 0.45)
    weights["position"] = 0.2
    if len(parts) <= 1:
        return None, True, parts
    total = sum(weights.values())
    score = sum(parts[k] * weights[k] for k in parts) / total
    return round(score * 100), len(parts) < 4, {k: round(v, 2) for k, v in parts.items()}


def recommendation(kw: Keyword) -> tuple[str, str]:
    pos = kw.gsc_position or kw.serp_position
    t = kw.target_url
    k = kw.keyword
    if pos is not None and pos <= 3:
        return f"Protect: keep {t or 'the ranking page'} fresh and well linked; watch competitors for '{k}'.", "Refresh existing page"
    if pos is not None and pos <= 10:
        return f"Push into the top 3: sharpen the title/meta on {t or 'the ranking page'} around '{k}' to lift CTR, add an FAQ block.", "Title/meta + FAQ"
    if pos is not None and pos <= 20:
        return f"Striking distance: strengthen {t or 'the ranking page'} with a section answering '{k}' and add internal links from related pages.", "Expand existing page"
    if t:
        return f"Optimise {t} for '{k}' (title, H1, intro and a dedicated section).", "On-page optimisation"
    if kw.intent in ("transactional", "commercial") or any(w in k.lower() for w in BUYER_WORDS):
        local = any(c.lower() in k.lower() for c in (get_setting_cache.get("cities") or []))
        return ("Create a dedicated landing page with genuinely local information (delivery, showroom/factory visit, "
                "projects) — avoid thin doorway pages." if local else
                "Create or improve a collection/landing page targeting this buyer keyword."), \
               "Local landing page" if local else "Collection / landing page"
    return f"Write a helpful buying guide or blog article answering '{k}', linking to the relevant collection.", "Blog / buying guide"


get_setting_cache: dict = {}


def priority_label(score: int | None) -> str:
    if score is None:
        return "Unscored"
    return "High" if score >= 70 else "Medium" if score >= 45 else "Low"


def rescore(db: Session, kws: list[Keyword] | None = None) -> None:
    get_setting_cache["cities"] = get_setting(db, "local_cities") or []
    for kw in kws or db.query(Keyword).all():
        kw.opportunity_score, kw.opportunity_partial, _ = opportunity(kw)
        kw.recommended_action, _ = recommendation(kw)
        if not kw.target_url:
            u = suggest_target(db, kw.keyword)
            if u:
                kw.target_url, kw.target_url_source = u, "crawl match (suggested)"
    db.commit()


def to_dict(kw: Keyword, cities: list[str]) -> dict:
    score, partial, parts = opportunity(kw)
    get_setting_cache["cities"] = cities
    action, content = recommendation(kw)
    d = {c: getattr(kw, c) for c in ("id", "keyword", "topic", "category", "intent", "intent_source", "is_tracked",
                                    "target_url", "target_url_source", "search_volume", "keyword_difficulty", "cpc",
                                    "competition", "metrics_source", "gsc_position", "gsc_clicks", "gsc_impressions",
                                    "serp_position", "source", "notes")}
    d.update(opportunity_score=score, opportunity_partial=partial, opportunity_parts=parts, recommended_action=action,
             suggested_content=content, priority=priority_label(score), flags=flags(kw, cities),
             metrics_updated_at=kw.metrics_updated_at.isoformat() + "Z" if kw.metrics_updated_at else None,
             gsc_updated_at=kw.gsc_updated_at.isoformat() + "Z" if kw.gsc_updated_at else None,
             volume_label="estimate" if kw.search_volume is not None else "not available",
             difficulty_label="estimate" if kw.keyword_difficulty is not None else "not available")
    return d


def normalise(k: str) -> str:
    k = re.sub(r"\s+", " ", (k or "").strip().lower())
    if not k or len(k) > 200:
        raise BadInput("Keyword must be 1–200 characters.")
    return k


def add_keyword(db: Session, keyword: str, *, topic: str = "", category: str = "", source: str = "manual",
                tracked: bool = False, target_url: str = "", intent: str = "", intent_source: str = "") -> Keyword:
    k = normalise(keyword)
    existing = db.query(Keyword).filter_by(keyword=k).first()
    if existing:
        if tracked:
            existing.is_tracked = True
        db.commit()
        return existing
    if target_url:
        from ..settings_store import assert_own_site
        assert_own_site(target_url)
    kw = Keyword(keyword=k, topic=topic, category=category, source=source, is_tracked=tracked, target_url=target_url,
                 target_url_source="manual" if target_url else "", intent=intent, intent_source=intent_source)
    db.add(kw)
    db.commit()
    return kw


def suggest_target(db: Session, keyword: str) -> str:
    audit = latest_audit(db)
    if not audit:
        return ""
    words = set(re.findall(r"\w+", keyword.lower())) - {"in", "for", "the", "best", "of", "and", "a", "near", "me"}
    if not words:
        return ""
    best, best_score = "", 0.0
    for url, title, h1 in db.query(CrawledPage.url, CrawledPage.title, CrawledPage.h1).filter(
            CrawledPage.audit_id == audit.id, CrawledPage.status_code == 200, CrawledPage.indexable.is_(True)):
        text = f"{title} {' '.join(h1 or [])} {url.replace('-', ' ')}".lower()
        tw = set(re.findall(r"\w+", text))
        s = len(words & tw) / len(words)
        if s > best_score:
            best, best_score = url, s
    return best if best_score >= 0.6 else ""


# ------------------------------------------------------------------------------------------------ discovery
def ai_expand(db: Session, seeds: list[str], per_seed: int = 15) -> list[dict]:
    if not is_connected(db, "claude"):
        raise NotConnected("claude")
    from ..integrations.claude import Claude
    cities = get_setting(db, "local_cities") or []
    prompt = (f"Suggest search keywords Indian buyers would type for these Oakcraft topics: {seeds}.\n"
              f"For each topic give up to {per_seed} keywords across these types: commercial, transactional, "
              f"informational, long_tail, local (use these cities: {', '.join(cities[:10])}), product, buyer_intent.\n"
              "Do NOT give search volumes or difficulty — they will be fetched from a data provider.\n"
              'Return JSON: {"keywords": [{"keyword": str, "topic": str, "category": str, "intent": '
              '"transactional|commercial|informational|navigational"}]}')
    from .prompts import system_base
    with Claude(db) as c:
        out = c.complete_json(system_base(db), prompt, max_tokens=6000)
    return out.get("keywords", [])


def discover(db: Session, seeds: list[str] | None = None, *, use_ai: bool = True, use_provider: bool = True,
             include_local: bool = True, log=print) -> dict:
    seeds = [s for s in (seeds or get_setting(db, "keyword_seed_topics") or []) if s.strip()][:20]
    added, sources = 0, []
    if use_ai and is_connected(db, "claude"):
        for item in ai_expand(db, seeds):
            try:
                kw = add_keyword(db, item["keyword"], topic=item.get("topic", ""), category=item.get("category", ""),
                                 source="ai_suggested", intent=item.get("intent", ""), intent_source="AI suggestion")
                added += 1 if kw.created_at and (utcnow() - kw.created_at).total_seconds() < 5 else 0
            except BadInput:
                continue
        sources.append("Claude (ideas only, no metrics)")
    if use_provider and is_connected(db, "dataforseo"):
        from ..integrations.dataforseo import DataForSEO
        loc = int(get_setting(db, "location_code") or 2356)
        lang = get_setting(db, "language_code") or "en"
        with DataForSEO(db) as d:
            for seed in seeds:
                try:
                    for it in d.keyword_suggestions(seed, location_code=loc, language_code=lang, limit=60):
                        if not it.get("keyword"):
                            continue
                        kw = add_keyword(db, it["keyword"], topic=seed, source="provider")
                        kw.search_volume = it.get("search_volume")
                        kw.cpc = it.get("cpc")
                        kw.competition = it.get("competition")
                        kw.keyword_difficulty = it.get("keyword_difficulty")
                        if it.get("intent") and not kw.intent:
                            kw.intent, kw.intent_source = it["intent"], "DataForSEO Labs"
                        kw.metrics_source = "DataForSEO Labs keyword suggestions (estimates)"
                        kw.metrics_updated_at = utcnow()
                        added += 1
                    db.commit()
                except Exception as e:
                    log(f"Keyword suggestions failed for '{seed}': {e}")
        sources.append("DataForSEO keyword suggestions (estimates)")
    if include_local:
        for city in (get_setting(db, "local_cities") or [])[:6]:
            for seed in seeds[:5]:
                base = re.sub(r"\s+in\s+(india|delhi)$", "", seed)
                try:
                    add_keyword(db, f"{base} in {city.lower()}", topic=seed, category="local", source="local_template")
                except BadInput:
                    pass
        sources.append("Local city templates (no metrics until enriched)")
    enriched = enrich_metrics(db, log=log)
    try:
        sync_gsc_positions(db)
    except NotConnected:
        pass
    rescore(db)
    return {"added_or_updated": added, "sources": sources, "enriched": enriched}


def enrich_metrics(db: Session, keywords: list[Keyword] | None = None, log=print) -> int:
    if not is_connected(db, "dataforseo"):
        return 0
    from ..integrations.dataforseo import DataForSEO
    kws = keywords or db.query(Keyword).filter((Keyword.search_volume.is_(None)) |
                                               (Keyword.metrics_updated_at < utcnow() - timedelta(days=30))).limit(2000).all()
    if not kws:
        return 0
    loc = int(get_setting(db, "location_code") or 2356)
    lang = get_setting(db, "language_code") or "en"
    names = [k.keyword for k in kws]
    with DataForSEO(db) as d:
        vol = d.search_volume(names, location_code=loc, language_code=lang)
        try:
            kd = d.keyword_difficulty(names, location_code=loc, language_code=lang)
        except Exception as e:
            log(f"Keyword difficulty unavailable: {e}")
            kd = {}
        try:
            intents = d.search_intent(names, language_code=lang)
        except Exception as e:
            log(f"Search intent unavailable: {e}")
            intents = {}
    for k in kws:
        v = vol.get(k.keyword)
        if v:
            k.search_volume, k.cpc, k.competition = v["search_volume"], v["cpc"], v["competition"]
            k.metrics_source = VOLUME_SOURCE + ("; " + KD_SOURCE if k.keyword in kd else "")
        if k.keyword in kd:
            k.keyword_difficulty = kd[k.keyword]
        if k.keyword in intents and k.intent_source in ("", "AI suggestion"):
            k.intent, k.intent_source = intents[k.keyword], "DataForSEO Labs"
        k.metrics_updated_at = utcnow()
    db.commit()
    return len(kws)


def sync_gsc_positions(db: Session) -> int:
    from .analytics import gsc_rows, today_ist
    end = today_ist() - timedelta(days=3)
    start = end - timedelta(days=27)
    rows = gsc_rows(db, start, end, ["query", "page"], limit=25000)
    best: dict[str, dict] = {}
    agg: dict[str, dict] = {}
    for r in rows:
        q = r["query"].lower()
        a = agg.setdefault(q, {"clicks": 0, "impressions": 0, "pos_w": 0.0})
        a["clicks"] += r["clicks"]
        a["impressions"] += r["impressions"]
        a["pos_w"] += r["position"] * r["impressions"]
        if q not in best or r["clicks"] > best[q]["clicks"] or (r["clicks"] == best[q]["clicks"] and r["impressions"] > best[q]["impressions"]):
            best[q] = r
    n = 0
    for kw in db.query(Keyword).all():
        a = agg.get(kw.keyword)
        if a and a["impressions"]:
            kw.gsc_position = round(a["pos_w"] / a["impressions"], 1)
            kw.gsc_clicks, kw.gsc_impressions = a["clicks"], a["impressions"]
            if not kw.target_url or kw.target_url_source != "manual":
                kw.target_url, kw.target_url_source = best[kw.keyword]["page"], "Search Console (page with most clicks)"
            n += 1
        else:
            kw.gsc_position = kw.gsc_clicks = kw.gsc_impressions = None
        kw.gsc_updated_at = utcnow()
    db.commit()
    return n


def import_gsc_queries(db: Session, min_impressions: int = 50) -> int:
    """Add real queries Oakcraft already gets impressions for (verified demand)."""
    from .analytics import gsc_rows, today_ist
    end = today_ist() - timedelta(days=3)
    rows = gsc_rows(db, end - timedelta(days=89), end, ["query"], limit=25000)
    n = 0
    for r in rows:
        if r["impressions"] >= min_impressions:
            try:
                add_keyword(db, r["query"], source="gsc")
                n += 1
            except (BadInput, Conflict):
                pass
    sync_gsc_positions(db)
    rescore(db)
    return n
