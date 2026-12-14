"""Local SEO for Delhi NCR and major Indian cities."""
from __future__ import annotations

import re

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import BadInput, NotConnected, NotFound
from ..integrations.base import is_connected, mark_sync
from ..models import CrawledPage, Keyword, LocalListing, Review, utcnow
from ..netguard import validate_public_url
from ..settings_store import get_setting, site_host
from .analytics import cached
from .audit_engine import latest_audit
from .crawler import EMAIL_RE, PHONE_RE

MAPS_TEMPLATE = "office chair manufacturer in {city}"


def _digits(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    return d[-10:] if len(d) >= 10 else d


def city_pages(db: Session, cities: list[str]) -> dict[str, list[dict]]:
    a = latest_audit(db)
    out = {c: [] for c in cities}
    if not a:
        return out
    for p in db.query(CrawledPage).filter(CrawledPage.audit_id == a.id, CrawledPage.status_code == 200):
        hay = f"{p.url} {p.title} {' '.join(p.h1 or [])}".lower()
        sample = ((p.data or {}).get("text_sample") or "").lower()
        for c in cities:
            cl = c.lower()
            if cl in hay:
                out[c].append({"url": p.url, "title": p.title, "dedicated": True})
            elif cl in sample:
                out[c].append({"url": p.url, "title": p.title, "dedicated": False})
    return out


def refresh_maps(db: Session, template: str | None = None, cities: list[str] | None = None, log=print) -> dict:
    if not is_connected(db, "dataforseo"):
        raise NotConnected("dataforseo")
    from ..integrations.dataforseo import DataForSEO
    template = template or MAPS_TEMPLATE
    cities = cities or (get_setting(db, "local_cities") or [])[:8]
    brand = (get_setting(db, "nap") or {}).get("business_name", "Oakcraft").lower()
    res = {}
    with DataForSEO(db) as d:
        for c in cities:
            kw = template.format(city=c)
            try:
                items = d.serp_maps(kw, location_name=f"{c},India" if c not in ("India",) else "India")
            except Exception as e:
                res[c] = {"keyword": kw, "error": str(e)}
                continue
            own = next((i for i in items if (i.get("domain") or "").endswith(site_host(db)) or brand in (i.get("title") or "").lower()), None)
            res[c] = {"keyword": kw, "oakcraft_position": own["position"] if own else None, "results": items[:10],
                      "fetched_at": utcnow().isoformat() + "Z"}
    from ..models import ApiCache
    row = db.get(ApiCache, "local:maps")
    if row:
        row.payload, row.fetched_at = res, utcnow()
    else:
        db.add(ApiCache(key="local:maps", payload=res, fetched_at=utcnow()))
    db.commit()
    log(f"Maps visibility refreshed for {len(res)} cities.")
    return res


def sync_gbp(db: Session, log=print) -> dict:
    if not is_connected(db, "gbp"):
        raise NotConnected("gbp")
    from ..integrations.gbp import BusinessProfile
    with BusinessProfile(db) as g:
        info = g.location_info()
        rv = g.reviews()
    for r in rv["reviews"]:
        row = db.query(Review).filter_by(review_id=r["review_id"]).first() or Review(review_id=r["review_id"])
        row.rating, row.comment, row.author, row.created, row.has_reply = r["rating"], r["comment"], r["author"], r["created"], r["has_reply"]
        row.fetched_at = utcnow()
        db.add(row)
    from ..models import ApiCache
    payload = {"info": info, "average_rating": rv.get("average_rating"), "total_reviews": rv.get("total_reviews")}
    row = db.get(ApiCache, "gbp:info")
    if row:
        row.payload, row.fetched_at = payload, utcnow()
    else:
        db.add(ApiCache(key="gbp:info", payload=payload, fetched_at=utcnow()))
    db.commit()
    mark_sync(db, "gbp", True)
    log(f"Business Profile: {len(rv['reviews'])} reviews synced.")
    return payload


def nap_consistency(db: Session) -> dict:
    nap = get_setting(db, "nap") or {}
    ok_phones = {_digits(p) for p in nap.get("phones", [])}
    ok_emails = {e.lower() for e in nap.get("emails", [])}
    a = latest_audit(db)
    site_issues = []
    if a:
        for p in db.query(CrawledPage).filter(CrawledPage.audit_id == a.id, CrawledPage.status_code == 200):
            phones = {_digits(x) for x in (p.data or {}).get("phones") or []}
            emails = {e for e in (p.data or {}).get("emails") or [] if site_host(db) in e}
            bad_p = sorted(x for x in phones if x and x not in ok_phones)
            bad_e = sorted(x for x in emails if x not in ok_emails)
            if bad_p or bad_e:
                site_issues.append({"url": p.url, "unexpected_phones": bad_p, "unexpected_emails": bad_e})
    return {"canonical_nap": nap, "site_pages_with_unexpected_contact_details": site_issues[:100],
            "note": "Contact details found on oakcraft.in pages compared with the business details in Settings."}


def check_listing(db: Session, listing: LocalListing) -> LocalListing:
    nap = get_setting(db, "nap") or {}
    validate_public_url(listing.url)
    try:
        with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": get_settings().user_agent}) as c:
            r = c.get(listing.url)
        listing.fetch_status = f"HTTP {r.status_code}"
        if r.status_code != 200:
            listing.consistent = None
            listing.mismatches = [f"Directory returned HTTP {r.status_code} (many directories block automated checks — verify manually)."]
        else:
            text = BeautifulSoup(r.text, "lxml").get_text(" ", strip=True)
            phones = {_digits(p) for p in PHONE_RE.findall(text)}
            emails = {e.lower() for e in EMAIL_RE.findall(text)}
            ok_phones = {_digits(p) for p in nap.get("phones", [])}
            name_found = (nap.get("business_name") or "Oakcraft").lower() in text.lower()
            mism = []
            if not name_found:
                mism.append("Business name not found on the listing page.")
            if phones and not (phones & ok_phones):
                mism.append(f"Phone numbers on listing ({', '.join(sorted(phones)[:3])}) do not match Settings.")
            if not phones:
                mism.append("No phone number readable on the listing (may be hidden behind a button).")
            listing.found = {"phones": sorted(phones)[:10], "emails": sorted(emails)[:10], "name_found": name_found}
            listing.mismatches = mism
            listing.consistent = not mism
    except httpx.HTTPError as e:
        listing.fetch_status = f"error: {e.__class__.__name__}"
        listing.consistent = None
        listing.mismatches = ["Could not fetch the listing page."]
    listing.last_checked = utcnow()
    db.commit()
    return listing


def overview(db: Session) -> dict:
    from ..models import ApiCache
    cities = get_setting(db, "local_cities") or []
    pages = city_pages(db, cities)
    maps = (db.get(ApiCache, "local:maps").payload if db.get(ApiCache, "local:maps") else {})
    gbp = db.get(ApiCache, "gbp:info")
    reviews = db.query(Review).order_by(Review.created.desc()).limit(50).all()
    kws = db.query(Keyword).all()
    per_city = []
    for c in cities:
        ckw = [k for k in kws if c.lower() in k.keyword]
        m = maps.get(c) or {}
        dedicated = [p for p in pages[c] if p["dedicated"]]
        recs = []
        if not dedicated:
            recs.append(f"No page targets {c}. Consider a {c} page only if you can add genuinely local content "
                        f"(delivery times, installation, client projects, showroom/factory visit) — avoid thin copies.")
        if m.get("oakcraft_position") is None and m.get("results"):
            recs.append(f"Oakcraft is not in the Google Maps top results for '{m.get('keyword')}'. Make sure the Business "
                        f"Profile lists the service area and categories that cover {c}.")
        if not ckw:
            recs.append(f"Add and track local keywords for {c} (Keywords → Discover).")
        tracked = [k for k in ckw if k.gsc_position]
        per_city.append({"city": c, "pages": pages[c][:10], "dedicated_pages": len(dedicated),
                         "keywords": [{"keyword": k.keyword, "volume": k.search_volume, "gsc_position": k.gsc_position}
                                      for k in ckw][:15],
                         "keywords_with_gsc_data": len(tracked), "maps": m, "recommendations": recs})
    return {"cities": per_city,
            "gbp": {"connected": is_connected(db, "gbp"), **(gbp.payload if gbp else {}),
                    "synced_at": gbp.fetched_at.isoformat() + "Z" if gbp else None},
            "reviews": [{"rating": r.rating, "comment": r.comment[:500], "author": r.author, "created": r.created,
                         "has_reply": r.has_reply} for r in reviews],
            "review_stats": _review_stats(db),
            "listings": [{"id": l.id, "directory": l.directory, "url": l.url, "consistent": l.consistent,
                          "fetch_status": l.fetch_status, "mismatches": l.mismatches,
                          "last_checked": l.last_checked.isoformat() + "Z" if l.last_checked else None}
                         for l in db.query(LocalListing).all()],
            "nap": nap_consistency(db),
            "maps_label": "Google Maps results via DataForSEO (observed at fetch time)",
            "gbp_label": "Google Business Profile API (verified, authorised account)"}


def _review_stats(db: Session) -> dict:
    rows = db.query(Review).all()
    if not rows:
        return {}
    rated = [r.rating for r in rows if r.rating]
    return {"count": len(rows), "average": round(sum(rated) / len(rated), 2) if rated else None,
            "unanswered": sum(1 for r in rows if not r.has_reply),
            "distribution": {str(i): sum(1 for r in rated if r == i) for i in range(1, 6)}}


def add_listing(db: Session, directory: str, url: str) -> LocalListing:
    if not directory.strip():
        raise BadInput("Directory name is required.")
    validate_public_url(url)
    l = LocalListing(directory=directory.strip()[:120], url=url)
    db.add(l)
    db.commit()
    return l


def get_listing(db: Session, lid: int) -> LocalListing:
    l = db.get(LocalListing, lid)
    if not l:
        raise NotFound("Listing not found.")
    return l
