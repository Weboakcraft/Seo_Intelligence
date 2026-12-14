"""Polite async website crawler. Respects robots.txt, follows redirects manually (to record chains),
reads XML sitemaps, extracts every on-page SEO signal the audit engine needs."""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable
from urllib import robotparser
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup
from lxml import etree

TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gclid", "fbclid",
                   "_pos", "_sid", "_ss", "_psq", "_fid", "srsltid", "ref", "mc_cid", "mc_eid"}
SKIP_SCHEMES = ("mailto:", "tel:", "javascript:", "data:", "sms:", "whatsapp:", "#")
MAX_BODY = 5 * 1024 * 1024
PHONE_RE = re.compile(r"(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SHOPIFY_NESTED_PRODUCT = re.compile(r"^/collections/[^/]+/products/[^/]+/?$")


def normalize_url(url: str, base: str | None = None) -> str | None:
    if not url:
        return None
    url = url.strip()
    if url.lower().startswith(SKIP_SCHEMES):
        return None
    if base:
        url = urljoin(base, url)
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    host = p.hostname.lower()
    port = p.port
    netloc = host if not port or (p.scheme == "http" and port == 80) or (p.scheme == "https" and port == 443) else f"{host}:{port}"
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k.lower() not in TRACKING_PARAMS])
    path = p.path or "/"
    return urlunparse((p.scheme.lower(), netloc, path, "", query, ""))


def classify_page(url: str) -> str:
    path = urlparse(url).path.rstrip("/") or "/"
    if path == "/":
        return "home"
    if path.startswith("/products/") or SHOPIFY_NESTED_PRODUCT.match(path + "/"):
        return "product"
    if path.startswith("/collections"):
        return "collection"
    if path.startswith("/blogs/"):
        return "article" if path.count("/") >= 3 else "blog"
    if path.startswith("/pages/"):
        return "page"
    if path.startswith("/policies/"):
        return "policy"
    if path.startswith(("/cart", "/account", "/checkout", "/search")):
        return "utility"
    return "other"


def simhash(text: str, bits: int = 64) -> int:
    words = re.findall(r"\w+", text.lower())
    if len(words) < 3:
        return 0
    v = [0] * bits
    for i in range(len(words) - 2):
        h = int(hashlib.md5(" ".join(words[i:i + 3]).encode()).hexdigest()[:16], 16)
        for b in range(bits):
            v[b] += 1 if (h >> b) & 1 else -1
    out = 0
    for b in range(bits):
        if v[b] > 0:
            out |= 1 << b
    return out


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


@dataclass
class Fetched:
    url: str
    final_url: str = ""
    status: int = 0
    chain: list = field(default_factory=list)
    headers: dict = field(default_factory=dict)
    body: bytes = b""
    elapsed_ms: int = 0
    error: str = ""
    loop: bool = False


class Crawler:
    def __init__(self, start_url: str, *, max_pages: int = 500, concurrency: int = 4,
                 user_agent: str = "OakcraftSEOBot/1.0", check_external: bool = True, check_images: bool = True,
                 delay_s: float = 0.15, timeout_s: float = 20.0, progress: Callable[[int, int], None] | None = None,
                 transport: httpx.AsyncBaseTransport | None = None, max_external_checks: int = 150,
                 max_image_checks: int = 200):
        self.start_url = normalize_url(start_url) or start_url
        sp = urlparse(self.start_url)
        self.scheme = sp.scheme
        self.host = (sp.hostname or "").lower()
        self.netloc = sp.netloc.lower()
        self.port_suffix = f":{sp.port}" if sp.port else ""
        bare = self.host.removeprefix("www.")
        self.site_hosts = {bare, "www." + bare}
        self.max_pages = max_pages
        self.concurrency = concurrency
        self.ua = user_agent
        self.ua_token = user_agent.split("/")[0]
        self.check_external = check_external
        self.check_images = check_images
        self.delay_s = delay_s
        self.timeout_s = timeout_s
        self.progress = progress
        self.transport = transport
        self.max_external_checks = max_external_checks
        self.max_image_checks = max_image_checks
        self.robots: robotparser.RobotFileParser | None = None
        self.result: dict = {}

    # ------------------------------------------------------------------ helpers
    def is_internal(self, url: str) -> bool:
        return (urlparse(url).hostname or "").lower() in self.site_hosts

    def allowed(self, url: str) -> bool:
        if self.robots is None:
            return True
        return self.robots.can_fetch(self.ua_token, url)

    async def fetch(self, client: httpx.AsyncClient, url: str, method: str = "GET", follow: bool = True) -> Fetched:
        res = Fetched(url=url)
        current = url
        seen = set()
        t0 = time.monotonic()
        for _ in range(11):
            if current in seen:
                res.loop = True
                res.error = "redirect loop"
                break
            seen.add(current)
            try:
                async with client.stream(method, current, follow_redirects=False) as r:
                    status = r.status_code
                    headers = {k.lower(): v for k, v in r.headers.items()}
                    body = b""
                    if method == "GET" and status < 300:
                        async for chunk in r.aiter_bytes():
                            body += chunk
                            if len(body) > MAX_BODY:
                                break
            except httpx.HTTPError as e:
                res.error = f"{e.__class__.__name__}: {e}"[:300]
                res.status = 0
                break
            res.chain.append([current, status])
            res.status = status
            res.headers = headers
            if 300 <= status < 400 and "location" in headers and follow:
                nxt = normalize_url(headers["location"], current)
                if not nxt:
                    break
                current = nxt
                continue
            res.body = body
            break
        res.final_url = current
        res.elapsed_ms = int((time.monotonic() - t0) * 1000)
        return res

    # ------------------------------------------------------------------ robots & sitemaps
    async def load_robots(self, client) -> dict:
        url = f"{self.scheme}://{self.netloc}/robots.txt"
        f = await self.fetch(client, url)
        info = {"url": url, "status": f.status, "content": "", "sitemaps": [], "error": f.error,
                "blocks_all": False, "disallow_count": 0}
        if f.status == 200 and f.body:
            text = f.body.decode("utf-8", "replace")[:200_000]
            info["content"] = text
            rp = robotparser.RobotFileParser()
            rp.parse(text.splitlines())
            self.robots = rp
            info["sitemaps"] = list(rp.site_maps() or [])
            info["disallow_count"] = len(re.findall(r"(?im)^\s*disallow\s*:\s*\S", text))
            info["blocks_all"] = not rp.can_fetch(self.ua_token, self.start_url) and not rp.can_fetch("Googlebot", self.start_url)
            info["googlebot_blocked_home"] = not rp.can_fetch("Googlebot", self.start_url)
        return info

    async def load_sitemaps(self, client, robots_sitemaps: list[str]) -> dict:
        roots = robots_sitemaps or [f"{self.scheme}://{self.netloc}/sitemap.xml"]
        info = {"roots": roots, "sitemaps": [], "urls": {}, "errors": []}
        queue = deque(roots)
        seen = set()
        while queue and len(seen) < 60:
            sm = queue.popleft()
            if sm in seen:
                continue
            seen.add(sm)
            f = await self.fetch(client, sm)
            entry = {"url": sm, "status": f.status, "type": None, "url_count": 0, "error": f.error}
            if f.status != 200 or not f.body:
                entry["error"] = entry["error"] or f"HTTP {f.status}"
                info["errors"].append(entry)
                info["sitemaps"].append(entry)
                continue
            body = f.body
            if body[:2] == b"\x1f\x8b":
                try:
                    body = gzip.decompress(body)
                except OSError:
                    pass
            try:
                root = etree.fromstring(body, parser=etree.XMLParser(recover=False, resolve_entities=False, no_network=True))
            except etree.XMLSyntaxError as e:
                entry["error"] = f"Invalid XML: {e}"[:300]
                info["errors"].append(entry)
                info["sitemaps"].append(entry)
                continue
            tag = etree.QName(root).localname
            entry["type"] = tag
            if tag == "sitemapindex":
                for loc in root.iter("{*}loc"):
                    if loc.text:
                        queue.append(loc.text.strip())
                        entry["url_count"] += 1
            elif tag == "urlset":
                for u in root.iter("{*}url"):
                    loc = u.find("{*}loc")
                    lastmod = u.find("{*}lastmod")
                    if loc is not None and loc.text:
                        n = normalize_url(loc.text.strip())
                        if n:
                            info["urls"][n] = {"lastmod": lastmod.text.strip() if lastmod is not None and lastmod.text else None,
                                               "sitemap": sm}
                            entry["url_count"] += 1
            else:
                entry["error"] = f"Unexpected root element <{tag}>"
                info["errors"].append(entry)
            info["sitemaps"].append(entry)
        return info

    # ------------------------------------------------------------------ page parsing
    def parse_page(self, f: Fetched) -> dict:
        html = f.body.decode("utf-8", "replace")
        soup = BeautifulSoup(html, "lxml")
        base = f.final_url
        head = soup.head or soup
        titles = [t.get_text(" ", strip=True) for t in soup.find_all("title") if not t.find_parent("svg")]

        def metas(name: str) -> list[str]:
            return [m.get("content", "").strip() for m in soup.find_all("meta", attrs={"name": re.compile(f"^{name}$", re.I)})]

        canon = [normalize_url(l.get("href", ""), base) or l.get("href", "") for l in soup.find_all("link", rel=True)
                 if "canonical" in [r.lower() for r in l.get("rel", [])]]
        rel_next = [l.get("href") for l in soup.find_all("link", rel=True) if "next" in [r.lower() for r in l.get("rel", [])]]
        rel_prev = [l.get("href") for l in soup.find_all("link", rel=True) if "prev" in [r.lower() for r in l.get("rel", [])]]
        hreflang = [{"lang": l.get("hreflang"), "href": l.get("href")} for l in soup.find_all("link", hreflang=True)]
        h1 = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
        h2 = [h.get_text(" ", strip=True) for h in soup.find_all("h2")][:40]
        h3 = [h.get_text(" ", strip=True) for h in soup.find_all("h3")][:40]

        json_ld, schema_types, schema_errors = [], [], []
        for s in soup.find_all("script", type=re.compile("ld\\+json", re.I)):
            raw = s.string or s.get_text() or ""
            try:
                data = json.loads(raw)
                json_ld.append(data)
                for node in _iter_schema_nodes(data):
                    t = node.get("@type")
                    for tt in (t if isinstance(t, list) else [t]):
                        if tt:
                            schema_types.append(str(tt))
            except json.JSONDecodeError as e:
                schema_errors.append(f"Invalid JSON-LD: {e.msg} at line {e.lineno}")
        microdata = sorted({(it.get("itemtype") or "").rsplit("/", 1)[-1] for it in soup.find_all(attrs={"itemtype": True})} - {""})

        images = []
        for img in soup.find_all("img"):
            src = img.get("src") or img.get("data-src") or ""
            if src.startswith("data:"):
                continue
            n = normalize_url(src.replace("{width}", "800"), base) if src else None
            images.append({"src": n or src, "has_alt_attr": img.has_attr("alt"), "alt": (img.get("alt") or "").strip(),
                           "decorative": img.get("role") == "presentation" or img.get("aria-hidden") == "true"})

        internal_links, external_links, nested_product_links = [], [], 0
        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            n = normalize_url(href, base)
            if not n:
                continue
            rel = [r.lower() for r in a.get("rel", [])]
            item = {"url": n, "anchor": a.get_text(" ", strip=True)[:120], "nofollow": "nofollow" in rel}
            if self.is_internal(n):
                if SHOPIFY_NESTED_PRODUCT.match(urlparse(n).path):
                    nested_product_links += 1
                internal_links.append(item)
            else:
                external_links.append(item)

        mixed = []
        if f.final_url.startswith("https://"):
            for tag, attr in (("img", "src"), ("script", "src"), ("iframe", "src"), ("source", "src"), ("video", "src"),
                              ("audio", "src")):
                for el in soup.find_all(tag):
                    v = el.get(attr) or ""
                    if v.startswith("http://"):
                        mixed.append(v)
            for l in soup.find_all("link", href=True):
                if "stylesheet" in [r.lower() for r in l.get("rel", [])] and l["href"].startswith("http://"):
                    mixed.append(l["href"])

        scripts = len(soup.find_all("script"))
        noscript_text = " ".join(n.get_text(" ", strip=True) for n in soup.find_all("noscript"))
        for t in soup(["script", "style", "noscript", "template", "svg", "iframe"]):
            t.decompose()
        body = soup.body or soup
        full_text = body.get_text(" ", strip=True)
        main = soup.find("main") or soup.find(attrs={"role": "main"})
        if main is None:
            for t in body.find_all(["nav", "header", "footer"]):
                t.decompose()
            main_text = body.get_text(" ", strip=True)
        else:
            main_text = main.get_text(" ", strip=True)
        words = re.findall(r"\w+", main_text)
        viewport = metas("viewport")
        lang = (soup.html.get("lang") if soup.html else "") or ""
        og = {m.get("property"): m.get("content") for m in soup.find_all("meta", property=re.compile("^og:"))}
        return {
            "titles": titles, "title": titles[0] if titles else "", "meta_descriptions": metas("description"),
            "meta_robots": ", ".join(metas("robots") + metas("googlebot")).lower(),
            "x_robots_tag": f.headers.get("x-robots-tag", "").lower(), "canonicals": canon,
            "h1": h1, "h2": h2, "h3": h3, "rel_next": rel_next, "rel_prev": rel_prev, "hreflang": hreflang,
            "json_ld_count": len(json_ld), "schema_types": sorted(set(schema_types)), "schema_errors": schema_errors,
            "schema_nodes": [n for d in json_ld for n in _iter_schema_nodes(d)][:30], "microdata_types": microdata,
            "images": images, "internal_links": internal_links, "external_links": external_links,
            "nested_product_links": nested_product_links, "mixed_content": sorted(set(mixed))[:30],
            "viewport": viewport[0] if viewport else "", "lang": lang, "og": og,
            "word_count": len(words), "full_word_count": len(re.findall(r"\w+", full_text)),
            "text_hash": hashlib.sha1(" ".join(words).lower().encode()).hexdigest() if words else "",
            "simhash": str(simhash(main_text)), "html_bytes": len(f.body), "scripts": scripts,
            "noscript_words": len(re.findall(r"\w+", noscript_text)),
            "phones": sorted({re.sub(r"[\s-]", "", p) for p in PHONE_RE.findall(full_text)})[:10],
            "emails": sorted({e.lower() for e in EMAIL_RE.findall(full_text)})[:10],
            "text_sample": main_text[:600],
        }

    # ------------------------------------------------------------------ main loop
    async def run(self) -> dict:
        t_start = time.monotonic()
        limits = httpx.Limits(max_connections=self.concurrency * 2, max_keepalive_connections=self.concurrency)
        async with httpx.AsyncClient(timeout=self.timeout_s, limits=limits, transport=self.transport,
                                     headers={"User-Agent": self.ua, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                                              "Accept-Language": "en-IN,en;q=0.9"}) as client:
            robots = await self.load_robots(client)
            sitemaps = await self.load_sitemaps(client, robots.get("sitemaps") or [])
            https_info = await self.check_https(client)

            pages: dict[str, dict] = {}
            depth: dict[str, int] = {self.start_url: 0}
            inlinks: dict[str, int] = {}
            link_q: deque = deque([self.start_url])
            sm_q: deque = deque(u for u in sitemaps["urls"] if self.is_internal(u))
            queued = {self.start_url} | set(sm_q)
            blocked: list[str] = []
            truncated = False
            in_flight = 0
            lock = asyncio.Lock()
            done_event = asyncio.Event()

            async def next_url():
                nonlocal in_flight
                async with lock:
                    if len(pages) + in_flight >= self.max_pages:
                        return None
                    q = link_q if link_q else sm_q
                    if not q:
                        return None
                    in_flight += 1
                    return q.popleft()

            async def worker():
                nonlocal in_flight, truncated
                while True:
                    url = await next_url()
                    if url is None:
                        async with lock:
                            if in_flight == 0 or len(pages) >= self.max_pages:
                                return
                        await asyncio.sleep(0.05)
                        continue
                    try:
                        if not self.allowed(url):
                            blocked.append(url)
                            continue
                        f = await self.fetch(client, url)
                        rec = {"url": url, "final_url": f.final_url, "status": f.status, "chain": f.chain,
                               "redirect_loop": f.loop, "error": f.error, "response_ms": f.elapsed_ms,
                               "content_type": f.headers.get("content-type", ""), "in_sitemap": url in sitemaps["urls"],
                               "hsts": "strict-transport-security" in f.headers, "page_type": classify_page(url)}
                        is_html = "html" in rec["content_type"] and f.status == 200
                        if is_html:
                            rec.update(self.parse_page(f))
                            d = depth.get(url, None)
                            new_links = []
                            for l in rec["internal_links"]:
                                u = l["url"]
                                inlinks[u] = inlinks.get(u, 0) + 1
                                if d is not None and (u not in depth or depth[u] > d + 1):
                                    depth[u] = d + 1
                                if SHOPIFY_NESTED_PRODUCT.match(urlparse(u).path):
                                    continue  # canonical duplicates of /products/…; counted, not crawled
                                new_links.append(u)
                            async with lock:
                                for u in new_links:
                                    if u not in queued:
                                        if len(queued) >= self.max_pages * 3:
                                            truncated = True
                                            continue
                                        queued.add(u)
                                        link_q.append(u)
                        elif f.final_url != url and f.status == 200 and self.is_internal(f.final_url):
                            pass
                        async with lock:
                            pages[url] = rec
                        if self.progress:
                            self.progress(len(pages), self.max_pages)
                        await asyncio.sleep(self.delay_s)
                    finally:
                        async with lock:
                            in_flight -= 1

            await asyncio.gather(*[worker() for _ in range(self.concurrency)])
            if link_q or sm_q:
                truncated = True

            # targets of internal links that were never crawled (limit reached) – check status cheaply
            for u, rec in pages.items():
                rec["depth"] = depth.get(u)
                rec["inlinks"] = inlinks.get(u, 0)

            ext_status = await self.check_links(client, pages) if self.check_external else {}
            img_sizes = await self.check_image_sizes(client, pages) if self.check_images else {}

        return {"start_url": self.start_url, "host": self.host, "robots": robots, "sitemaps": sitemaps,
                "https": https_info, "pages": list(pages.values()), "blocked_by_robots": blocked,
                "truncated": truncated, "external_status": ext_status, "image_sizes": img_sizes,
                "duration_s": round(time.monotonic() - t_start, 1), "max_pages": self.max_pages}

    async def check_https(self, client) -> dict:
        info = {"https_ok": None, "http_redirects_to_https": None, "alt_host_redirects": None, "hsts": None, "error": ""}
        bare = self.host.removeprefix("www.")
        alt = ("www." + bare) if not self.host.startswith("www.") else bare
        home_https = await self.fetch(client, f"https://{self.netloc}/", follow=False)
        info["https_ok"] = home_https.status != 0 and not home_https.error
        if home_https.error:
            info["error"] = home_https.error
        info["hsts"] = "strict-transport-security" in home_https.headers
        if self.scheme == "https":
            http_home = await self.fetch(client, f"http://{self.netloc}/", follow=False)
            loc = http_home.headers.get("location", "")
            info["http_status"] = http_home.status
            info["http_redirects_to_https"] = http_home.status in (301, 308) and loc.startswith("https://")
            info["http_redirect_type"] = http_home.status
        alt_f = await self.fetch(client, f"{self.scheme}://{alt}{self.port_suffix}/", follow=False)
        info["alt_host"] = alt
        info["alt_host_status"] = alt_f.status
        loc = alt_f.headers.get("location", "")
        info["alt_host_redirects"] = (alt_f.status in (301, 308) and (urlparse(loc).hostname or "") == self.host) or alt_f.status == 0
        return info

    async def _head_status(self, client, url: str) -> tuple[int, str]:
        try:
            r = await client.head(url, follow_redirects=True, timeout=10)
            if r.status_code in (403, 405, 501) or r.status_code >= 500:
                r = await client.get(url, follow_redirects=True, timeout=12)
            return r.status_code, ""
        except httpx.HTTPError as e:
            return 0, e.__class__.__name__

    async def check_links(self, client, pages: dict) -> dict:
        targets = []
        seen = set()
        for rec in pages.values():
            for l in rec.get("external_links", []):
                u = l["url"]
                if u not in seen:
                    seen.add(u)
                    targets.append(u)
        targets = targets[: self.max_external_checks]
        sem = asyncio.Semaphore(6)
        out: dict[str, dict] = {}

        async def one(u):
            async with sem:
                st, err = await self._head_status(client, u)
                out[u] = {"status": st, "error": err}

        await asyncio.gather(*[one(u) for u in targets])
        return out

    async def check_image_sizes(self, client, pages: dict) -> dict:
        imgs = []
        seen = set()
        for rec in pages.values():
            for im in rec.get("images", []):
                u = im["src"]
                if u and u.startswith("http") and u not in seen:
                    seen.add(u)
                    imgs.append(u)
        imgs = imgs[: self.max_image_checks]
        sem = asyncio.Semaphore(6)
        out: dict[str, dict] = {}

        async def one(u):
            async with sem:
                try:
                    r = await client.head(u, follow_redirects=True, timeout=10)
                    size = int(r.headers.get("content-length", 0) or 0)
                    out[u] = {"status": r.status_code, "bytes": size or None, "type": r.headers.get("content-type", "")}
                except (httpx.HTTPError, ValueError) as e:
                    out[u] = {"status": 0, "bytes": None, "error": e.__class__.__name__}

        await asyncio.gather(*[one(u) for u in imgs])
        return out


def _iter_schema_nodes(data):
    if isinstance(data, list):
        for d in data:
            yield from _iter_schema_nodes(d)
    elif isinstance(data, dict):
        if "@graph" in data:
            yield from _iter_schema_nodes(data["@graph"])
        if "@type" in data:
            yield data


def crawl_site(start_url: str, **kw) -> dict:
    return asyncio.run(Crawler(start_url, **kw).run())
