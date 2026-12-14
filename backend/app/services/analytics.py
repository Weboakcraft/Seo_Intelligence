"""Google Search Console + GA4: daily sync, KPIs, period comparisons and data-backed diagnosis.
Everything here is VERIFIED first-party Google data. If a source is not connected, callers get NotConnected."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import BadInput
from ..integrations.base import mark_sync, require_connected
from ..models import ApiCache, MetricDaily, utcnow
from ..settings_store import get_setting

PRESETS = {"today": 0, "yesterday": 1, "7d": 7, "30d": 30, "90d": 90, "6m": 182, "12m": 365}


def today_ist() -> date:
    return datetime.now(ZoneInfo(get_settings().timezone)).date()


def resolve_range(preset: str = "30d", start: str | None = None, end: str | None = None,
                  lag_days: int | None = None) -> dict:
    t = today_ist()
    lag = 2 if lag_days is None else lag_days
    if preset == "custom":
        if not start or not end:
            raise BadInput("Custom range needs start and end dates (YYYY-MM-DD).")
        s, e = date.fromisoformat(start), date.fromisoformat(end)
        if s > e:
            raise BadInput("Start date is after end date.")
        if (e - s).days > 16 * 31:
            raise BadInput("Search Console keeps 16 months of data; choose a shorter range.")
        fresh = e >= t - timedelta(days=lag)
    elif preset == "today":
        s = e = t
        fresh = True
    elif preset == "yesterday":
        s = e = t - timedelta(days=1)
        fresh = True
    elif preset in PRESETS:
        e = t - timedelta(days=lag)
        s = e - timedelta(days=PRESETS[preset] - 1)
        fresh = False
    else:
        raise BadInput(f"Unknown date preset {preset}")
    n = (e - s).days + 1
    return {"start": s, "end": e, "prev_start": s - timedelta(days=n), "prev_end": s - timedelta(days=1), "days": n,
            "preset": preset, "fresh": fresh,
            "note": "Includes fresh (preliminary) Google data that can still change." if fresh else
                    f"Ends {lag} days ago because Google finalises Search Console data with a ~2-day delay."}


def cached(db: Session, key: str, ttl_s: int, fn: Callable):
    row = db.get(ApiCache, key)
    if row and (utcnow() - row.fetched_at).total_seconds() < ttl_s:
        return row.payload
    data = fn()
    if row:
        row.payload, row.fetched_at = data, utcnow()
    else:
        db.add(ApiCache(key=key[:200], payload=data, fetched_at=utcnow()))
    db.commit()
    return data


def _upsert(db: Session, source: str, day: date, dimension: str, dim_value: str, metrics: dict) -> None:
    row = db.query(MetricDaily).filter_by(source=source, day=day, dimension=dimension, dim_value=dim_value).first()
    if row:
        row.metrics, row.fetched_at = metrics, utcnow()
    else:
        db.add(MetricDaily(source=source, day=day, dimension=dimension, dim_value=dim_value, metrics=metrics))


# ------------------------------------------------------------------------------------------------ sync
def sync_gsc(db: Session, days: int = 480, log=print) -> int:
    require_connected(db, "gsc")
    from ..integrations.google import SearchConsole
    end = today_ist() - timedelta(days=1)
    start = end - timedelta(days=days)
    n = 0
    try:
        with SearchConsole(db) as g:
            for r in g.query(start, end, ["date"], data_state="all"):
                _upsert(db, "gsc", date.fromisoformat(r["date"]), "total", "", _m(r)); n += 1
            short = end - timedelta(days=95)
            for dim in ("device", "country"):
                for r in g.query(short, end, ["date", dim], data_state="all"):
                    _upsert(db, "gsc", date.fromisoformat(r["date"]), dim, r[dim], _m(r)); n += 1
        db.commit()
        mark_sync(db, "gsc", True)
        log(f"GSC: stored {n} daily rows.")
    except Exception as e:
        db.rollback()
        mark_sync(db, "gsc", False, str(e))
        raise
    return n


def _m(r: dict) -> dict:
    return {"clicks": r["clicks"], "impressions": r["impressions"], "ctr": r["ctr"], "position": r["position"]}


def sync_ga4(db: Session, days: int = 480, log=print) -> int:
    require_connected(db, "ga4")
    from ..integrations.google import ORGANIC_FILTER, Analytics4
    end = today_ist() - timedelta(days=1)
    start = end - timedelta(days=days)
    leads = get_setting(db, "lead_events") or []
    n = 0
    try:
        with Analytics4(db) as ga:
            rows = ga.run_report_conv(start, end, ["date"], ["sessions", "activeUsers", "engagedSessions",
                                                              "engagementRate", "keyEvents", "totalRevenue"],
                                      dimension_filter=ORGANIC_FILTER)
            lead_by_day: dict[str, int] = defaultdict(int)
            if leads:
                lf = {"andGroup": {"expressions": [ORGANIC_FILTER, {"filter": {"fieldName": "eventName", "inListFilter": {"values": leads}}}]}}
                for r in ga.run_report(start, end, ["date"], ["eventCount"], dimension_filter=lf):
                    lead_by_day[r["date"]] += int(r["eventCount"])
            for r in rows:
                d = datetime.strptime(r["date"], "%Y%m%d").date()
                _upsert(db, "ga4", d, "total", "", {"sessions": r.get("sessions", 0), "users": r.get("activeUsers", 0),
                                                    "engaged_sessions": r.get("engagedSessions", 0),
                                                    "engagement_rate": r.get("engagementRate", 0),
                                                    "key_events": r.get("keyEvents", 0), "revenue": r.get("totalRevenue", 0),
                                                    "leads": lead_by_day.get(r["date"], 0)}); n += 1
            short = end - timedelta(days=95)
            for r in ga.run_report(short, end, ["date", "sessionDefaultChannelGroup"], ["sessions"]):
                d = datetime.strptime(r["date"], "%Y%m%d").date()
                _upsert(db, "ga4", d, "channel", r["sessionDefaultChannelGroup"], {"sessions": r["sessions"]}); n += 1
        db.commit()
        mark_sync(db, "ga4", True)
        log(f"GA4: stored {n} daily rows.")
    except Exception as e:
        db.rollback()
        mark_sync(db, "ga4", False, str(e))
        raise
    return n


# ------------------------------------------------------------------------------------------------ reads
def daily(db: Session, source: str, start: date, end: date, dimension: str = "total") -> list[MetricDaily]:
    return (db.query(MetricDaily).filter(MetricDaily.source == source, MetricDaily.dimension == dimension,
                                         MetricDaily.day >= start, MetricDaily.day <= end)
            .order_by(MetricDaily.day).all())


def series(db: Session, source: str, metric: str, start: date, end: date, grain: str = "day") -> list[dict]:
    buckets: dict[str, float] = defaultdict(float)
    weights: dict[str, float] = defaultdict(float)
    for r in daily(db, source, start, end):
        key = r.day.isoformat() if grain == "day" else (r.day - timedelta(days=r.day.weekday())).isoformat() \
            if grain == "week" else r.day.strftime("%Y-%m")
        v = r.metrics.get(metric) or 0
        if metric == "position":  # impression-weighted
            w = r.metrics.get("impressions") or 0
            buckets[key] += v * w
            weights[key] += w
        elif metric in ("ctr", "engagement_rate"):
            buckets[key] += v
            weights[key] += 1
        else:
            buckets[key] += v
    out = []
    for k in sorted(buckets):
        val = buckets[k] / weights[k] if weights.get(k) else buckets[k]
        out.append({"period": k, "value": round(val, 4)})
    return out


def gsc_totals(db: Session, start: date, end: date, fresh: bool = False) -> dict:
    require_connected(db, "gsc")
    from ..integrations.google import SearchConsole

    def fetch():
        with SearchConsole(db) as g:
            rows = g.query(start, end, [], data_state="all" if fresh else "final")
        r = rows[0] if rows else {"clicks": 0, "impressions": 0, "ctr": 0, "position": 0}
        return {"clicks": r["clicks"], "impressions": r["impressions"], "ctr": r["ctr"], "position": r["position"]}
    return cached(db, f"gsc:tot:{start}:{end}:{fresh}", 3 * 3600, fetch)


def gsc_rows(db: Session, start: date, end: date, dims: list[str], limit: int = 25000, fresh: bool = False,
             filters: list[dict] | None = None) -> list[dict]:
    require_connected(db, "gsc")
    from ..integrations.google import SearchConsole

    def fetch():
        with SearchConsole(db) as g:
            return g.query(start, end, dims, row_limit=min(limit, 25000), max_rows=limit,
                           data_state="all" if fresh else "final", filters=filters)
    import hashlib
    fk = hashlib.md5(str(filters).encode()).hexdigest()[:12] if filters else ""
    key = f"gsc:rows:{','.join(dims)}:{start}:{end}:{fresh}:{limit}:{fk}"
    return cached(db, key, 3 * 3600, fetch)


def ga4_totals(db: Session, start: date, end: date) -> dict:
    require_connected(db, "ga4")
    from ..integrations.google import ORGANIC_FILTER, Analytics4
    leads = get_setting(db, "lead_events") or []

    def fetch():
        with Analytics4(db) as ga:
            rows = ga.run_report_conv(start, end, [], ["sessions", "activeUsers", "engagedSessions", "engagementRate",
                                                       "averageSessionDuration", "keyEvents", "totalRevenue"],
                                      dimension_filter=ORGANIC_FILTER)
            r = rows[0] if rows else {}
            lead_count = 0
            if leads:
                lf = {"andGroup": {"expressions": [ORGANIC_FILTER, {"filter": {"fieldName": "eventName",
                                                                               "inListFilter": {"values": leads}}}]}}
                lr = ga.run_report(start, end, ["eventName"], ["eventCount"], dimension_filter=lf)
                lead_count = sum(int(x["eventCount"]) for x in lr)
                lead_breakdown = {x["eventName"]: int(x["eventCount"]) for x in lr}
            else:
                lead_breakdown = {}
        return {"sessions": r.get("sessions", 0), "users": r.get("activeUsers", 0),
                "engaged_sessions": r.get("engagedSessions", 0), "engagement_rate": r.get("engagementRate", 0),
                "avg_session_s": r.get("averageSessionDuration", 0), "key_events": r.get("keyEvents", 0),
                "revenue": r.get("totalRevenue", 0), "leads": lead_count, "lead_breakdown": lead_breakdown,
                "lead_events_configured": leads}
    return cached(db, f"ga4:tot:{start}:{end}", 3 * 3600, fetch)


def ga4_rows(db: Session, start: date, end: date, dims: list[str], metrics: list[str], organic: bool = True,
             limit: int = 100) -> list[dict]:
    require_connected(db, "ga4")
    from ..integrations.google import ORGANIC_FILTER, Analytics4

    def fetch():
        with Analytics4(db) as ga:
            return ga.run_report_conv(start, end, dims, metrics, dimension_filter=ORGANIC_FILTER if organic else None,
                                      limit=limit, order_by_metric=metrics[0])
    return cached(db, f"ga4:rows:{','.join(dims)}:{','.join(metrics)}:{start}:{end}:{organic}:{limit}", 3 * 3600, fetch)


def page_queries(db: Session, url: str, limit: int = 20) -> list[dict]:
    e = today_ist() - timedelta(days=3)
    s = e - timedelta(days=27)
    rows = gsc_rows(db, s, e, ["query"], limit=1000,
                    filters=[{"dimension": "page", "operator": "equals", "expression": url}])
    rows.sort(key=lambda r: -r["impressions"])
    return [{"query": r["query"], "clicks": r["clicks"], "impressions": r["impressions"],
             "position": round(r["position"], 1), "ctr": round(r["ctr"], 4)} for r in rows[:limit]]


# ------------------------------------------------------------------------------------------------ analysis
EXPECTED_CTR = {1: 0.28, 2: 0.15, 3: 0.10, 4: 0.07, 5: 0.05, 6: 0.04, 7: 0.03, 8: 0.025, 9: 0.02, 10: 0.018}


def expected_ctr(pos: float) -> float:
    p = max(1, round(pos))
    return EXPECTED_CTR.get(p, 0.01 if p <= 20 else 0.003)


def pct(a: float, b: float) -> float | None:
    if not b:
        return None
    return round((a - b) / b * 100, 1)


def compare_periods(db: Session, rng: dict) -> dict:
    """Current vs previous equivalent period, with a data-backed explanation of the change."""
    out: dict = {"range": {k: str(v) for k, v in rng.items() if k in ("start", "end", "prev_start", "prev_end")},
                 "note": rng["note"], "gsc": None, "ga4": None, "findings": []}
    try:
        cur = gsc_totals(db, rng["start"], rng["end"], rng["fresh"])
        prev = gsc_totals(db, rng["prev_start"], rng["prev_end"])
        out["gsc"] = {"current": cur, "previous": prev,
                      "change_pct": {k: pct(cur[k], prev[k]) for k in ("clicks", "impressions", "ctr", "position")}}
        out["findings"] += diagnose(db, rng, cur, prev)
    except Exception as e:
        out["gsc_error"] = getattr(e, "message", str(e))
    try:
        cur = ga4_totals(db, rng["start"], rng["end"])
        prev = ga4_totals(db, rng["prev_start"], rng["prev_end"])
        out["ga4"] = {"current": cur, "previous": prev,
                      "change_pct": {k: pct(cur[k], prev[k]) for k in ("sessions", "users", "key_events", "leads", "revenue")}}
    except Exception as e:
        out["ga4_error"] = getattr(e, "message", str(e))
    return out


def diagnose(db: Session, rng: dict, cur: dict, prev: dict) -> list[dict]:
    f: list[dict] = []
    dc = cur["clicks"] - prev["clicks"]
    if prev["clicks"] == 0 and cur["clicks"] == 0:
        return [{"type": "info", "basis": "verified", "text": "No Search Console clicks in either period."}]
    # decomposition: clicks = impressions × CTR
    imp_effect = (cur["impressions"] - prev["impressions"]) * (prev["ctr"] or 0)
    ctr_effect = (cur["ctr"] - prev["ctr"]) * cur["impressions"]
    direction = "rose" if dc > 0 else "fell" if dc < 0 else "stayed flat"
    f.append({"type": "summary", "basis": "verified",
              "text": f"Clicks {direction} by {abs(round(dc))} ({pct(cur['clicks'], prev['clicks'])}%). About "
                      f"{round(imp_effect)} clicks come from the change in impressions (demand/visibility) and "
                      f"{round(ctr_effect)} from the change in CTR."})
    dp = cur["position"] - prev["position"]
    if abs(dp) >= 0.5:
        f.append({"type": "position", "basis": "verified",
                  "text": f"Average position moved from {prev['position']:.1f} to {cur['position']:.1f} "
                          f"({'worse' if dp > 0 else 'better'})."})
    for dim in ("query", "page", "device", "country"):
        try:
            a = {r[dim]: r for r in gsc_rows(db, rng["start"], rng["end"], [dim], limit=5000, fresh=rng["fresh"])}
            b = {r[dim]: r for r in gsc_rows(db, rng["prev_start"], rng["prev_end"], [dim], limit=5000)}
        except Exception:
            continue
        deltas = []
        for k in set(a) | set(b):
            d = (a.get(k, {}).get("clicks", 0)) - (b.get(k, {}).get("clicks", 0))
            if d:
                deltas.append((d, k, a.get(k, {}).get("position"), b.get(k, {}).get("position")))
        deltas.sort(key=lambda x: x[0] if dc < 0 else -x[0])
        top = [x for x in deltas[:5] if (x[0] < 0) == (dc < 0)]
        if top and dc:
            items = "; ".join(f"{k} ({'+' if d > 0 else ''}{d} clicks"
                              + (f", pos {pb:.1f}→{pa:.1f}" if pa and pb else "") + ")" for d, k, pa, pb in top)
            f.append({"type": f"top_{dim}", "basis": "verified",
                      "text": f"Largest contributors by {dim}: {items}."})
    if dc < 0 and cur["impressions"] < prev["impressions"] and abs(dp) < 0.5:
        f.append({"type": "inference", "basis": "inference",
                  "text": "Impressions fell while position held steady, which points to lower search demand "
                          "(seasonality or market) rather than a ranking problem. Compare with the same period last year."})
    if dc < 0 and dp >= 1:
        f.append({"type": "inference", "basis": "inference",
                  "text": "Positions worsened, so the drop is mainly a ranking loss. Check the queries/pages above for "
                          "competitor changes, recent edits, and new technical issues in the latest audit."})
    return f


def ranking_counts(db: Session, start: date, end: date) -> dict:
    rows = gsc_rows(db, start, end, ["query"], limit=25000)
    return {"total": len(rows), "top3": sum(1 for r in rows if r["position"] <= 3),
            "top10": sum(1 for r in rows if r["position"] <= 10), "top20": sum(1 for r in rows if r["position"] <= 20),
            "top100": sum(1 for r in rows if r["position"] <= 100)}


def pages_performance(db: Session, rng: dict, limit: int = 20) -> dict:
    cur = gsc_rows(db, rng["start"], rng["end"], ["page"], limit=5000, fresh=rng["fresh"])
    prev = {r["page"]: r for r in gsc_rows(db, rng["prev_start"], rng["prev_end"], ["page"], limit=5000)}
    top = sorted(cur, key=lambda r: -r["clicks"])[:limit]
    under = []
    for r in cur:
        exp = expected_ctr(r["position"])
        p = prev.get(r["page"])
        drop = pct(r["clicks"], p["clicks"]) if p else None
        reasons = []
        if r["impressions"] >= 100 and r["ctr"] < exp * 0.5:
            reasons.append(f"CTR {r['ctr']*100:.1f}% is less than half the typical {exp*100:.1f}% for position {r['position']:.0f}")
        if drop is not None and drop <= -30 and (p["clicks"] or 0) >= 10:
            reasons.append(f"clicks down {abs(drop)}% vs previous period")
        if 8 <= r["position"] <= 20 and r["impressions"] >= 100:
            reasons.append(f"striking distance (avg position {r['position']:.1f})")
        if reasons:
            under.append({**r, "reasons": reasons, "prev_clicks": p["clicks"] if p else None})
    under.sort(key=lambda r: -r["impressions"])
    return {"top": top, "underperforming": under[:limit]}
