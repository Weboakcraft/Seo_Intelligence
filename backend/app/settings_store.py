"""Site-level settings stored in the database (editable by admins in Settings)."""
from __future__ import annotations

import copy
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from .config import get_settings
from .models import Setting, utcnow

DEFAULTS: dict[str, Any] = {
    # site_url / site_domain are fixed (oakcraft.in) and read-only — see config.OAKCRAFT_SITE_URL
    "company_name": "Oakcraft Furniture",
    "platform": "shopify",
    "gsc_property": "",          # e.g. "sc-domain:oakcraft.in" or "https://oakcraft.in/"
    "ga4_property_id": "",       # e.g. "properties/123456789"
    "gsc_data_delay_days": 2,
    "lead_events": ["generate_lead", "form_submit", "contact", "whatsapp_click", "click_to_call"],
    "crawl_max_pages": None,     # filled from env
    "thin_content_words": 250,
    "large_image_kb": 300,
    "check_external_links": True,
    "check_image_sizes": True,
    "psi_template_urls": [],     # empty = auto-pick home/collection/product/article from crawl
    "url_inspection_sample": 40,
    "auto_prepare_proposals": 10,   # AI drafts up to N fix proposals per daily run (approval still required)
    "rank_devices": ["desktop", "mobile"],
    "rank_locations": [
        {"label": "India", "location_name": "India"},
        {"label": "Delhi", "location_name": "New Delhi,Delhi,India"},
    ],
    "language_code": "en",
    "location_code": 2356,       # DataForSEO / Google Ads code for India
    "local_cities": ["Delhi", "New Delhi", "Gurgaon", "Noida", "Faridabad", "Ghaziabad", "Mumbai", "Bengaluru",
                     "Hyderabad", "Chennai", "Pune", "Kolkata", "Ahmedabad", "Jaipur", "Chandigarh", "Lucknow"],
    "keyword_seed_topics": [
        "office chair manufacturer", "office furniture manufacturer", "recliner manufacturer", "sofa manufacturer",
        "wooden table manufacturer", "workstation manufacturer", "institutional furniture supplier",
        "furniture manufacturer in delhi", "furniture manufacturer in india",
    ],
    "competitors_seed": [
        {"name": "Green Soul", "domain": "greensoul.online"},
        {"name": "Wakefit", "domain": "wakefit.co"},
        {"name": "Featherlite", "domain": "featherlitefurniture.com"},
        {"name": "Cellbell", "domain": "cellbell.in"},
        {"name": "The Sleep Company", "domain": "thesleepcompany.in"},
        {"name": "beAAtho", "domain": "beaatho.com"},
        {"name": "Ergoflex", "domain": "ergoflex.in"},
    ],
    "nap": {
        "business_name": "Oakcraft",
        "phones": ["+91 87005 40830", "+91 99107 59285"],
        "emails": ["contact@oakcraft.in"],
        "address": "",
        "city": "Delhi",
    },
    # Facts the AI may state. Anything in `to_confirm` must never appear in generated content.
    "brand_facts": {
        "confirmed": [
            "Brand name: Oakcraft (premium sub-brand: Oakluxe)",
            "Office chair and office furniture manufacturer based in Delhi, India (factory in Delhi NCR)",
            "Founded 2017",
            "Factory about 3,000 sq m with a team of 100+",
            "Sells on oakcraft.in, Flipkart, Amazon and GeM (Government e-Marketplace)",
            "Phone +91 87005 40830, email contact@oakcraft.in",
            "Range: mesh chairs, leatherette executive chairs, medium-back chairs, visitor chairs, gaming chairs, "
            "recliners, bar stools, study/office tables, bookshelves, chair spare parts",
        ],
        "to_confirm": [
            "Warranty length (product pages say 1 year; other pages say 2 or 3 years) — say 'warranty as stated on each product page'",
            "Certifications (BIFMA, ISO 9001, ISO 45001, GREENGUARD) — do not mention",
            "'50,000+ happy customers' — do not mention",
        ],
    },
    "report_email_to": None,     # filled from env (default marketing@oakcraft.in)
    "report_email_enabled": False,
    "schedule": {"daily": "06:30", "weekly": "MON 07:00", "monthly": "1 07:30"},
}


READ_ONLY = {"site_url", "site_domain"}


def _defaults() -> dict[str, Any]:
    d = copy.deepcopy(DEFAULTS)
    s = get_settings()
    d["site_url"] = s.default_site_url
    d["site_domain"] = (urlparse(s.default_site_url).hostname or "").removeprefix("www.")
    d["crawl_max_pages"] = s.crawl_max_pages
    d["report_email_to"] = s.report_email_to
    return d


def get_setting(db: Session, key: str) -> Any:
    if key in READ_ONLY:
        return _defaults()[key]
    row = db.get(Setting, key)
    if row is not None:
        return row.value
    return _defaults().get(key)


def all_settings(db: Session) -> dict[str, Any]:
    out = _defaults()
    for row in db.query(Setting).all():
        if row.key not in READ_ONLY:
            out[row.key] = row.value
    return out


def set_setting(db: Session, key: str, value: Any) -> None:
    if key in READ_ONLY:
        from .errors import Forbidden
        raise Forbidden("The website is a fixed project setting (oakcraft.in) and cannot be changed.")
    if key not in DEFAULTS:
        from .errors import BadInput
        raise BadInput(f"Unknown setting: {key}")
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value, updated_at=utcnow()))
    else:
        row.value = value
        row.updated_at = utcnow()
    db.commit()


def site_url(db: Session | None = None) -> str:
    return get_settings().default_site_url


def site_host(db: Session | None = None) -> str:
    return (urlparse(site_url()).hostname or "").lower().removeprefix("www.")


def assert_own_site(url: str) -> str:
    """Only URLs on the managed website (oakcraft.in) may be analysed or changed."""
    from .errors import BadInput
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if host != site_host():
        raise BadInput(f"This platform manages only {site_host()}. '{url}' is outside the managed website.")
    return url
