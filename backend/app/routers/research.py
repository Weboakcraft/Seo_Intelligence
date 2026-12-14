"""Keywords, rank tracking, competitors, backlinks & outreach, local SEO, analytics."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit_log import record
from ..db import get_db
from ..errors import NotFound
from ..integrations.base import is_connected
from ..models import Backlink, Competitor, GapKeyword, Keyword, OutreachRecord, utcnow
from ..ratelimit import client_ip, rate_limit
from ..security import Principal, require
from ..services import analytics as an
from ..services import backlinks as bl
from ..services import competitors as comp
from ..services import keywords as kw
from ..services import local_seo, rankings
from ..settings_store import get_setting

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------------------------------- keywords
@router.get("/keywords")
def list_keywords(flag: str = Query("", max_length=30), q: str = Query("", max_length=200), tracked: bool | None = None,
                  p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    qs = db.query(Keyword)
    if q:
        qs = qs.filter(Keyword.keyword.ilike(f"%{q}%"))
    if tracked is not None:
        qs = qs.filter(Keyword.is_tracked.is_(tracked))
    cities = get_setting(db, "local_cities") or []
    rows = [kw.to_dict(k, cities) for k in qs.order_by(Keyword.opportunity_score.desc().nullslast(), Keyword.id).limit(3000)]
    counts: dict = {}
    for r in rows:
        for f in r["flags"]:
            counts[f] = counts.get(f, 0) + 1
    if flag:
        rows = [r for r in rows if flag in r["flags"]]
    return {"items": rows, "flag_counts": counts, "total": len(rows),
            "sources": {"dataforseo": is_connected(db, "dataforseo"), "gsc": is_connected(db, "gsc"),
                        "claude": is_connected(db, "claude")},
            "labels": {"volume": kw.VOLUME_SOURCE, "difficulty": kw.KD_SOURCE,
                       "position": "Search Console average position, last 28 days (verified)"}}


class KeywordIn(BaseModel):
    keyword: str = Field(min_length=1, max_length=200)
    topic: str = Field(default="", max_length=120)
    tracked: bool = True
    target_url: str = Field(default="", max_length=1000)


@router.post("/keywords")
def add_keyword(body: KeywordIn, request: Request, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    k = kw.add_keyword(db, body.keyword, topic=body.topic, tracked=body.tracked, target_url=body.target_url)
    if is_connected(db, "dataforseo"):
        try:
            kw.enrich_metrics(db, [k])
        except Exception:
            pass
    kw.rescore(db, [k])
    record(db, p, "keyword.added", k.keyword, ip=client_ip(request))
    return kw.to_dict(k, get_setting(db, "local_cities") or [])


class KeywordPatch(BaseModel):
    is_tracked: bool | None = None
    target_url: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)
    topic: str | None = Field(default=None, max_length=120)
    intent: Literal["transactional", "commercial", "informational", "navigational", ""] | None = None


@router.patch("/keywords/{kid}")
def patch_keyword(kid: int, body: KeywordPatch, request: Request, p: Principal = Depends(require("manage_seo_data")),
                  db: Session = Depends(get_db)):
    k = db.get(Keyword, kid)
    if not k:
        raise NotFound("Keyword not found.")
    ch = body.model_dump(exclude_none=True)
    if "target_url" in ch and ch["target_url"]:
        from ..settings_store import assert_own_site
        assert_own_site(ch["target_url"])
        k.target_url_source = "manual"
    if "intent" in ch:
        k.intent_source = "manual"
    for a, v in ch.items():
        setattr(k, a, v)
    db.commit()
    kw.rescore(db, [k])
    record(db, p, "keyword.updated", k.keyword, ch, ip=client_ip(request))
    return kw.to_dict(k, get_setting(db, "local_cities") or [])


@router.delete("/keywords/{kid}")
def delete_keyword(kid: int, request: Request, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    k = db.get(Keyword, kid)
    if not k:
        raise NotFound("Keyword not found.")
    db.delete(k)
    db.commit()
    record(db, p, "keyword.deleted", k.keyword, ip=client_ip(request))
    return {"ok": True}


class DiscoverIn(BaseModel):
    seeds: list[str] = Field(default_factory=list, max_length=20)
    use_ai: bool = True
    use_provider: bool = True
    include_local: bool = True


@router.post("/keywords/discover", dependencies=[Depends(rate_limit("ai"))])
def discover(body: DiscoverIn, request: Request, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    res = kw.discover(db, [s[:120] for s in body.seeds], use_ai=body.use_ai, use_provider=body.use_provider,
                      include_local=body.include_local)
    record(db, p, "keywords.discover", ",".join(body.seeds)[:200], res, ip=client_ip(request))
    return res


@router.post("/keywords/enrich")
def enrich(p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    if not is_connected(db, "dataforseo"):
        from ..errors import NotConnected
        raise NotConnected("dataforseo")
    n = kw.enrich_metrics(db)
    kw.rescore(db)
    return {"enriched": n}


@router.post("/keywords/import-gsc")
def import_gsc(min_impressions: int = Query(50, ge=1), p: Principal = Depends(require("manage_seo_data")),
               db: Session = Depends(get_db)):
    from ..integrations.base import require_connected
    require_connected(db, "gsc")
    return {"imported": kw.import_gsc_queries(db, min_impressions)}


# ------------------------------------------------------------------------------------------- rankings
@router.get("/rankings")
def get_rankings(source: Literal["dataforseo", "gsc"] = "dataforseo", device: str = Query("desktop", max_length=10),
                 location: str | None = Query(None, max_length=120), p: Principal = Depends(require("view")),
                 db: Session = Depends(get_db)):
    s = rankings.summary(db, source=source, device=device, location=location)
    s["available_sources"] = {"dataforseo": is_connected(db, "dataforseo"), "gsc": is_connected(db, "gsc")}
    s["locations"] = [l["label"] for l in get_setting(db, "rank_locations") or []] if source == "dataforseo" else [rankings.GSC_LOCATION]
    s["devices"] = get_setting(db, "rank_devices") or ["desktop"] if source == "dataforseo" else ["desktop", "mobile", "tablet"]
    return s


@router.post("/rankings/track", dependencies=[Depends(rate_limit("scan"))])
def track_now(request: Request, p: Principal = Depends(require("run_scans")), db: Session = Depends(get_db)):
    out = {}
    if is_connected(db, "dataforseo"):
        out["serp"] = rankings.track_serp(db)
    if is_connected(db, "gsc"):
        out["gsc"] = rankings.track_gsc(db)
    if not out:
        from ..errors import NotConnected
        raise NotConnected("dataforseo", "Connect DataForSEO (SERP positions) or Search Console (average positions) to track rankings.")
    out["alerts"] = rankings.generate_alerts(db)
    record(db, p, "rankings.track_now", "", out, ip=client_ip(request))
    return out


@router.get("/rankings/locations")
def locations(q: str = Query("", max_length=80), p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    from ..integrations.base import require_connected
    from ..integrations.dataforseo import DataForSEO
    require_connected(db, "dataforseo")
    with DataForSEO(db) as d:
        return d.locations("in", q)


# ------------------------------------------------------------------------------------------- competitors
def _comp_dict(c: Competitor, db: Session) -> dict:
    return {"id": c.id, "domain": c.domain, "name": c.name, "metrics": c.metrics, "ai_analysis": c.ai_analysis,
            "updated_at": c.updated_at.isoformat() + "Z" if c.updated_at else None,
            "gap_keywords": db.query(GapKeyword).filter_by(competitor_id=c.id).count()}


@router.get("/competitors")
def list_competitors(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return {"items": [_comp_dict(c, db) for c in db.query(Competitor).order_by(Competitor.id)],
            "suggested": get_setting(db, "competitors_seed"), "provider_connected": is_connected(db, "dataforseo"),
            "label": comp.EST}


class CompIn(BaseModel):
    domain: str = Field(min_length=3, max_length=255)
    name: str = Field(default="", max_length=120)


@router.post("/competitors")
def add_competitor(body: CompIn, request: Request, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    c = comp.add(db, body.domain, body.name)
    record(db, p, "competitor.added", c.domain, ip=client_ip(request))
    return _comp_dict(c, db)


@router.delete("/competitors/{cid}")
def del_competitor(cid: int, request: Request, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    c = db.get(Competitor, cid)
    if not c:
        raise NotFound("Competitor not found.")
    db.delete(c)
    db.commit()
    record(db, p, "competitor.deleted", c.domain, ip=client_ip(request))
    return {"ok": True}


@router.post("/competitors/{cid}/refresh", dependencies=[Depends(rate_limit("scan"))])
def refresh_competitor(cid: int, p: Principal = Depends(require("run_scans")), db: Session = Depends(get_db)):
    c = db.get(Competitor, cid)
    if not c:
        raise NotFound("Competitor not found.")
    return _comp_dict(comp.refresh(db, c), db)


@router.get("/competitors/compare")
def compare(ids: str = Query("", max_length=100), p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()][:3]
    return comp.comparison(db, id_list or None)


@router.get("/competitors/gaps")
def gaps(competitor_id: int | None = None, p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    q = db.query(GapKeyword, Competitor.domain).join(Competitor, Competitor.id == GapKeyword.competitor_id)
    if competitor_id:
        q = q.filter(GapKeyword.competitor_id == competitor_id)
    tracked = {k for (k,) in db.query(Keyword.keyword)}
    return {"label": comp.EST, "items": [{"id": g.id, "keyword": g.keyword, "competitor": d, "position": g.competitor_position,
                                          "url": g.competitor_url, "volume": g.search_volume, "difficulty": g.keyword_difficulty,
                                          "in_keyword_list": g.keyword in tracked}
                                         for g, d in q.order_by(GapKeyword.search_volume.desc().nullslast()).limit(2000)]}


@router.post("/competitors/gaps/{gid}/add")
def add_gap(gid: int, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    g = db.get(GapKeyword, gid)
    if not g:
        raise NotFound("Gap keyword not found.")
    k = kw.add_keyword(db, g.keyword, source="competitor_gap", tracked=True)
    if k.search_volume is None:
        k.search_volume, k.keyword_difficulty = g.search_volume, g.keyword_difficulty
        k.metrics_source, k.metrics_updated_at = comp.EST, utcnow()
    db.commit()
    kw.rescore(db, [k])
    return {"ok": True, "keyword_id": k.id}


@router.post("/competitors/strategy", dependencies=[Depends(rate_limit("ai"))])
def strategy(ids: str = Query("", max_length=100), p: Principal = Depends(require("use_ai")), db: Session = Depends(get_db)):
    id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()][:3]
    out = comp.ai_strategy(db, id_list or None)
    for c in db.query(Competitor).filter(Competitor.id.in_(id_list or [c.id for c in db.query(Competitor).limit(3)])):
        c.ai_analysis = out
    db.commit()
    return out


# ------------------------------------------------------------------------------------------- backlinks & outreach
@router.get("/backlinks/overview")
def backlinks_overview(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return {**bl.overview(db), "provider_connected": is_connected(db, "dataforseo")}


@router.get("/backlinks/list")
def backlinks_list(status: str = Query("", max_length=10), flagged: bool | None = None, q: str = Query("", max_length=200),
                   p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    qs = db.query(Backlink)
    if status:
        qs = qs.filter_by(status=status)
    if flagged is not None:
        qs = qs.filter(Backlink.flagged.is_(flagged))
    if q:
        qs = qs.filter(Backlink.domain_from.ilike(f"%{q}%") | Backlink.anchor.ilike(f"%{q}%"))
    return [{"id": b.id, "source_url": b.source_url, "target_url": b.target_url, "domain": b.domain_from, "anchor": b.anchor,
             "anchor_type": bl.classify_anchor(b.anchor), "dofollow": b.dofollow, "domain_rank": b.domain_rank,
             "spam_score": b.spam_score, "first_seen": b.first_seen, "last_seen": b.last_seen, "status": b.status,
             "flagged": b.flagged, "flag_reasons": b.flag_reasons}
            for b in qs.order_by(Backlink.domain_rank.desc().nullslast()).limit(2000)]


@router.post("/backlinks/refresh", dependencies=[Depends(rate_limit("scan"))])
def backlinks_refresh(request: Request, p: Principal = Depends(require("run_scans")), db: Session = Depends(get_db)):
    snap = bl.refresh(db)
    record(db, p, "backlinks.refresh", "", {"backlinks": snap.summary.get("backlinks")}, ip=client_ip(request))
    return bl.overview(db)


@router.get("/backlinks/opportunities")
def backlink_opps(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return bl.opportunities(db)


class DisavowIn(BaseModel):
    entry: str = Field(min_length=5, max_length=1000)
    evidence: str = Field(min_length=20, max_length=4000)


@router.post("/backlinks/disavow-proposals")
def disavow_proposal(body: DisavowIn, request: Request, p: Principal = Depends(require("manage_seo_data")),
                     db: Session = Depends(get_db)):
    from ..services.approvals import to_dict
    prop = bl.propose_disavow(db, body.entry, body.evidence, p.email)
    record(db, p, "disavow.proposed", body.entry, ip=client_ip(request))
    return to_dict(prop, True)


@router.get("/backlinks/disavow.txt")
def disavow_txt(p: Principal = Depends(require("approve_changes")), db: Session = Depends(get_db)):
    return PlainTextResponse(bl.disavow_file(db), headers={"Content-Disposition": 'attachment; filename="oakcraft-disavow.txt"'})


class OutreachIn(BaseModel):
    target_domain: str = Field(min_length=3, max_length=255)
    contact: str = Field(default="", max_length=255)
    opportunity_type: str = Field(default="", max_length=60)
    status: Literal["planned", "contacted", "replied", "won", "lost"] = "planned"
    notes: str = Field(default="", max_length=4000)


def _out(o: OutreachRecord) -> dict:
    return {"id": o.id, "target_domain": o.target_domain, "contact": o.contact, "opportunity_type": o.opportunity_type,
            "status": o.status, "notes": o.notes, "created_by": o.created_by, "created_at": o.created_at.isoformat() + "Z",
            "updated_at": o.updated_at.isoformat() + "Z"}


@router.get("/outreach")
def list_outreach(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return [_out(o) for o in db.query(OutreachRecord).order_by(OutreachRecord.updated_at.desc())]


@router.post("/outreach")
def add_outreach(body: OutreachIn, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    o = OutreachRecord(**body.model_dump(), created_by=p.email)
    db.add(o)
    db.commit()
    return _out(o)


@router.patch("/outreach/{oid}")
def patch_outreach(oid: int, body: OutreachIn, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    o = db.get(OutreachRecord, oid)
    if not o:
        raise NotFound("Not found.")
    for k, v in body.model_dump().items():
        setattr(o, k, v)
    o.updated_at = utcnow()
    db.commit()
    return _out(o)


@router.delete("/outreach/{oid}")
def del_outreach(oid: int, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    db.query(OutreachRecord).filter_by(id=oid).delete()
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------------------------------- local SEO
@router.get("/local")
def local(p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    return {**local_seo.overview(db), "provider_connected": is_connected(db, "dataforseo")}


class MapsIn(BaseModel):
    template: str = Field(default=local_seo.MAPS_TEMPLATE, max_length=120)
    cities: list[str] = Field(default_factory=list, max_length=16)


@router.post("/local/maps-refresh", dependencies=[Depends(rate_limit("scan"))])
def maps_refresh(body: MapsIn, p: Principal = Depends(require("run_scans")), db: Session = Depends(get_db)):
    if "{city}" not in body.template:
        from ..errors import BadInput
        raise BadInput("The keyword template must contain {city}.")
    return local_seo.refresh_maps(db, body.template, body.cities or None)


@router.post("/local/gbp-sync")
def gbp_sync(p: Principal = Depends(require("run_scans")), db: Session = Depends(get_db)):
    return local_seo.sync_gbp(db)


class ListingIn(BaseModel):
    directory: str = Field(min_length=2, max_length=120)
    url: str = Field(min_length=10, max_length=1000)


@router.post("/local/listings")
def add_listing(body: ListingIn, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    l = local_seo.add_listing(db, body.directory, body.url)
    return {"id": l.id}


@router.post("/local/listings/{lid}/check", dependencies=[Depends(rate_limit("fetch"))])
def check_listing(lid: int, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    l = local_seo.check_listing(db, local_seo.get_listing(db, lid))
    return {"id": l.id, "consistent": l.consistent, "mismatches": l.mismatches, "fetch_status": l.fetch_status}


@router.delete("/local/listings/{lid}")
def del_listing(lid: int, p: Principal = Depends(require("manage_seo_data")), db: Session = Depends(get_db)):
    db.delete(local_seo.get_listing(db, lid))
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------------------------------- analytics
@router.get("/analytics")
def analytics(preset: str = Query("30d", max_length=10), start: str | None = Query(None, max_length=10),
              end: str | None = Query(None, max_length=10), p: Principal = Depends(require("view")), db: Session = Depends(get_db)):
    rng = an.resolve_range(preset, start, end)
    out = an.compare_periods(db, rng)
    out["connected"] = {"gsc": is_connected(db, "gsc"), "ga4": is_connected(db, "ga4")}
    if out["connected"]["gsc"]:
        try:
            out["queries"] = sorted(an.gsc_rows(db, rng["start"], rng["end"], ["query"], limit=5000, fresh=rng["fresh"]),
                                    key=lambda r: -r["clicks"])[:100]
            out["pages"] = an.pages_performance(db, rng, limit=50)
            out["series"] = {m: an.series(db, "gsc", m, rng["start"], rng["end"]) for m in ("clicks", "impressions", "ctr", "position")}
            out["devices"] = an.gsc_rows(db, rng["start"], rng["end"], ["device"], limit=10, fresh=rng["fresh"])
            out["countries"] = sorted(an.gsc_rows(db, rng["start"], rng["end"], ["country"], limit=250, fresh=rng["fresh"]),
                                      key=lambda r: -r["clicks"])[:15]
        except Exception as e:
            out["gsc_error"] = getattr(e, "message", str(e))
    if out["connected"]["ga4"]:
        try:
            out["landing_pages"] = an.ga4_rows(db, rng["start"], rng["end"], ["landingPagePlusQueryString"],
                                               ["sessions", "engagementRate", "keyEvents", "totalRevenue"], limit=50)
            out["channels"] = an.ga4_rows(db, rng["start"], rng["end"], ["sessionDefaultChannelGroup"], ["sessions", "keyEvents"],
                                          organic=False, limit=20)
            out["source_medium"] = an.ga4_rows(db, rng["start"], rng["end"], ["sessionSourceMedium"], ["sessions", "keyEvents"],
                                               organic=False, limit=25)
            out["ga4_series"] = {m: an.series(db, "ga4", m, rng["start"], rng["end"]) for m in ("sessions", "users", "leads", "key_events")}
        except Exception as e:
            out["ga4_error"] = getattr(e, "message", str(e))
    out["range"]["note"] = rng["note"]
    return out


@router.post("/analytics/sync", dependencies=[Depends(rate_limit("scan"))])
def analytics_sync(full: bool = False, p: Principal = Depends(require("run_scans")), db: Session = Depends(get_db)):
    res = {}
    if is_connected(db, "gsc"):
        res["gsc_rows"] = an.sync_gsc(db, days=480 if full else 30)
    if is_connected(db, "ga4"):
        res["ga4_rows"] = an.sync_ga4(db, days=480 if full else 30)
    return res
