"""Fetch a live page of the managed website (used by the on-page optimizer and change verification)."""
from __future__ import annotations

import httpx
from bs4 import BeautifulSoup

from ..config import get_settings
from ..netguard import validate_public_url
from ..settings_store import assert_own_site


def fetch_live(url: str, *, follow: bool = True, cache_bust: bool = True) -> dict:
    assert_own_site(url)
    validate_public_url(url)
    s = get_settings()
    params = {"_oak_verify": "1"} if cache_bust else None
    with httpx.Client(timeout=25, follow_redirects=follow, headers={"User-Agent": s.user_agent,
                                                                   "Cache-Control": "no-cache"}) as c:
        r = c.get(url, params=params)
    return {"status": r.status_code, "final_url": str(r.url).split("?_oak_verify")[0].replace("&_oak_verify=1", ""),
            "headers": {k.lower(): v for k, v in r.headers.items()}, "html": r.text if "html" in r.headers.get("content-type", "") else "",
            "text": r.text}


def page_facts(html: str) -> dict:
    soup = BeautifulSoup(html or "", "lxml")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "description"})
    canon = soup.find("link", rel=lambda v: v and "canonical" in [x.lower() for x in (v if isinstance(v, list) else [v])])
    robots = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "robots"})
    ld = [s.get_text() for s in soup.find_all("script", type=lambda v: v and "ld+json" in v.lower())]
    imgs = [{"src": i.get("src") or i.get("data-src") or "", "alt": i.get("alt")} for i in soup.find_all("img")]
    links = [a.get("href", "") for a in soup.find_all("a", href=True)]
    h1 = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    h2 = [h.get_text(" ", strip=True) for h in soup.find_all("h2")]
    h3 = [h.get_text(" ", strip=True) for h in soup.find_all("h3")]
    for t in soup(["script", "style", "noscript", "template", "svg"]):
        t.decompose()
    main = soup.find("main") or soup.body or soup
    text = main.get_text(" ", strip=True)
    return {"title": title, "meta_description": (meta.get("content", "") if meta else "").strip(),
            "canonical": canon.get("href", "") if canon else "", "meta_robots": (robots.get("content", "") if robots else "").lower(),
            "json_ld": ld, "images": imgs, "links": links, "h1": h1, "h2": h2, "h3": h3, "text": text,
            "word_count": len(text.split())}
