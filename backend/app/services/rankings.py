"""Rank tracking. Two sources, never mixed:
  * 'dataforseo' — observed Google positions for a location + device (licensed SERP API, no scraping);
  * 'gsc'        — Google Search Console average position per query and device (verified first-party data).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..errors import NotConnected
from ..integrations.base import is_connected, mark_sync
from ..models import Alert, Competitor, Keyword, RankSnapshot, utcnow
from ..settings_store import get_setting, site_host
from .analytics import today_ist

GSC_LOCATION = "All locations (GSC average)"


def _snap(db, kw_id, day, device, location, domain, position, url, source, features=None):
    row = db.query(RankSnapshot).filter_by(keyword_id=kw_id, day=day, device=device, location=location,
                                           domain=domain).first()
    if row is None:
        row = RankSnapshot(keyword_id=kw_id, day=day, device=device, location=location, domain=domain)
        db.add(row)
    row.position, row.url, row.source, row.serp_features = position, url or "", source, features or []


def track_serp(db: Session, log=print) -> int:
    if not is_connected(db, "dataforseo"):
        raise NotConnected("dataforseo")
    from ..integrations.dataforseo import DataForSEO
    kws = db.query(Keyword).filter_by(is_tracked=True).all()
    comps = [c.domain for c in db.query(Competitor).all()]
    own = site_host(db)
    devices = get_setting(db, "rank_devices") or ["desktop"]
    locations = get_setting(db, "rank_locations") or [{"label": "India", "location_name": "India"}]
    lang = get_setting(db, "language_code") or "en"
    day = today_ist()
    n = 0
    with DataForSEO(db) as d:
        for kw in kws:
            for loc in locations:
                for dev in devices:
                    try:
                        serp = d.serp_organic(kw.keyword, location_name=loc["location_name"], language_code=lang, device=dev)
                    except Exception as e:
                        log(f"SERP failed for '{kw.keyword}' {loc['label']}/{dev}: {e}")
                        continue
                    pos, url = d.position_for(serp, own)
                    _snap(db, kw.id, day, dev, loc["label"], own, pos, url, "dataforseo", serp["features"])
                    for c in comps:
                        cp, cu = d.position_for(serp, c)
                        _snap(db, kw.id, day, dev, loc["label"], c, cp, cu, "dataforseo")
                    if loc is locations[0] and dev == devices[0]:
                        kw.serp_position = pos
                    n += 1
            db.commit()
    mark_sync(db, "dataforseo", True)
    return n


def track_gsc(db: Session, days_back: int = 3) -> int:
    from .analytics import gsc_rows
    kws = {k.keyword: k for k in db.query(Keyword).filter_by(is_tracked=True).all()}
    if not kws:
        return 0
    own = site_host(db)
    n = 0
    end = today_ist() - timedelta(days=2)
    for offset in range(days_back):
        d = end - timedelta(days=offset)
        rows = gsc_rows(db, d, d, ["query", "device"], limit=25000)
        for r in rows:
            kw = kws.get(r["query"].lower())
            if kw:
                _snap(db, kw.id, d, r["device"].lower(), GSC_LOCATION, own, round(r["position"]), "", "gsc")
                n += 1
        db.commit()
    return n


def _latest_two(db, kw_id, device, location, domain, source, ref_day: date | None = None):
    q = db.query(RankSnapshot).filter_by(keyword_id=kw_id, device=device, location=location, domain=domain, source=source)
    rows = q.order_by(RankSnapshot.day.desc()).limit(60).all()
    return rows


def summary(db: Session, *, source: str = "dataforseo", device: str = "desktop", location: str | None = None) -> dict:
    own = site_host(db)
    if location is None:
        location = GSC_LOCATION if source == "gsc" else ((get_setting(db, "rank_locations") or [{"label": "India"}])[0]["label"])
    kws = db.query(Keyword).filter_by(is_tracked=True).all()
    rows, buckets = [], {"top3": 0, "top10": 0, "top20": 0, "top100": 0, "not_ranking": 0}
    improved, declined, new, lost = [], [], [], []
    for kw in kws:
        hist = _latest_two(db, kw.id, device, location, own, source)
        if not hist:
            rows.append({"keyword_id": kw.id, "keyword": kw.keyword, "position": None, "url": "", "day": None,
                         "change_1d": None, "change_7d": None, "change_30d": None, "history": [], "tracked_since": None})
            continue
        cur = hist[0]

        def at(days):
            target = cur.day - timedelta(days=days)
            for h in hist[1:]:
                if h.day <= target:
                    return h
            return None
        p1, p7, p30 = at(1), at(7), at(30)
        ch = lambda old: (None if old is None or old.position is None or cur.position is None else old.position - cur.position)
        rows.append({"keyword_id": kw.id, "keyword": kw.keyword, "position": cur.position, "url": cur.url,
                     "day": cur.day.isoformat(), "change_1d": ch(p1), "change_7d": ch(p7), "change_30d": ch(p30),
                     "volume": kw.search_volume, "history": [{"day": h.day.isoformat(), "position": h.position}
                                                              for h in reversed(hist[:30])],
                     "competitors": _competitor_positions(db, kw.id, cur.day, device, location, own)})
        p = cur.position
        if p is None:
            buckets["not_ranking"] += 1
        else:
            buckets["top3"] += p <= 3
            buckets["top10"] += p <= 10
            buckets["top20"] += p <= 20
            buckets["top100"] += p <= 100
        prev = p1 or (hist[1] if len(hist) > 1 else None)
        if prev is not None:
            if prev.position is None and p is not None:
                new.append(kw.keyword)
            elif prev.position is not None and p is None:
                lost.append(kw.keyword)
            elif prev.position is not None and p is not None:
                if p < prev.position:
                    improved.append({"keyword": kw.keyword, "from": prev.position, "to": p})
                elif p > prev.position:
                    declined.append({"keyword": kw.keyword, "from": prev.position, "to": p})
    return {"source": source, "source_label": "DataForSEO Google SERP (observed position)" if source == "dataforseo"
            else "Google Search Console (average position, verified)", "device": device, "location": location,
            "buckets": buckets, "keywords": rows, "improved": improved, "declined": declined, "new": new, "lost": lost,
            "tracked": len(kws)}


def _competitor_positions(db, kw_id, day, device, location, own):
    rows = db.query(RankSnapshot).filter(RankSnapshot.keyword_id == kw_id, RankSnapshot.day == day,
                                         RankSnapshot.device == device, RankSnapshot.location == location,
                                         RankSnapshot.domain != own).all()
    return {r.domain: r.position for r in rows}


def _alert(db: Session, kind: str, severity: str, title: str, key: str, **detail) -> bool:
    if db.query(Alert).filter_by(dedupe_key=key).first():
        return False
    db.add(Alert(kind=kind, severity=severity, title=title, dedupe_key=key[:200], detail=detail))
    return True


def generate_alerts(db: Session) -> int:
    n = 0
    own = site_host(db)
    for source in ("dataforseo", "gsc"):
        devices = (get_setting(db, "rank_devices") or ["desktop"]) if source == "dataforseo" else ["desktop", "mobile"]
        for dev in devices:
            s = summary(db, source=source, device=dev)
            label = f"{s['location']} · {dev} · {'SERP' if source == 'dataforseo' else 'GSC'}"
            day = today_ist().isoformat()
            for d in s["declined"]:
                if (d["from"] <= 20 and d["to"] - d["from"] >= 5) or (d["from"] <= 10 < d["to"]):
                    n += _alert(db, "ranking_drop", "high", f"Ranking drop: '{d['keyword']}' {d['from']} → {d['to']} ({label})",
                                f"drop:{source}:{dev}:{d['keyword']}:{day}", **d, source=source, device=dev)
            for d in s["improved"]:
                if d["from"] - d["to"] >= 5 or (d["from"] > 10 >= d["to"]):
                    n += _alert(db, "ranking_gain", "low", f"Improvement: '{d['keyword']}' {d['from']} → {d['to']} ({label})",
                                f"gain:{source}:{dev}:{d['keyword']}:{day}", **d, source=source, device=dev)
                if 11 <= d["to"] <= 15:
                    n += _alert(db, "ranking_opportunity", "medium",
                                f"Opportunity: '{d['keyword']}' now at {d['to']} — close to page 1 ({label})",
                                f"opp:{source}:{dev}:{d['keyword']}:{day}", **d)
            for k in s["new"]:
                n += _alert(db, "new_keyword", "low", f"Newly ranking: '{k}' ({label})", f"new:{source}:{dev}:{k}:{day}", keyword=k)
            for k in s["lost"]:
                n += _alert(db, "lost_keyword", "high", f"Lost ranking: '{k}' dropped out of the top 100 ({label})",
                            f"lost:{source}:{dev}:{k}:{day}", keyword=k)
    n += traffic_alerts(db)
    db.commit()
    return n


def traffic_alerts(db: Session) -> int:
    from .analytics import daily
    end = today_ist() - timedelta(days=2)
    cur = daily(db, "gsc", end - timedelta(days=6), end)
    prev = daily(db, "gsc", end - timedelta(days=13), end - timedelta(days=7))
    if len(cur) < 7 or len(prev) < 7:
        return 0
    c = sum(r.metrics.get("clicks", 0) for r in cur)
    p = sum(r.metrics.get("clicks", 0) for r in prev)
    n = 0
    if p >= 20 and c <= p * 0.75:
        n += _alert(db, "traffic_decline", "high",
                    f"Organic clicks down {round((1 - c / p) * 100)}% week on week ({p} → {c}, Search Console)",
                    f"traffic:{end.isoformat()}", current=c, previous=p)
    return n


def newly_indexed_pages(db: Session) -> int:
    """Pages that started receiving Google impressions in the last 3 days (verified via GSC page data)."""
    from .analytics import gsc_rows
    end = today_ist() - timedelta(days=2)
    recent = {r["page"] for r in gsc_rows(db, end - timedelta(days=2), end, ["page"], limit=5000) if r["impressions"] > 0}
    before = {r["page"] for r in gsc_rows(db, end - timedelta(days=30), end - timedelta(days=3), ["page"], limit=5000)}
    n = 0
    for page in sorted(recent - before)[:50]:
        n += _alert(db, "newly_indexed", "low", f"New page showing in Google: {page}", f"indexed:{page}", url=page)
    db.commit()
    return n
