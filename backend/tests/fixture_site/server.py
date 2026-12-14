"""A tiny Shopify-style test website with deliberate SEO problems, served on 127.0.0.1.

Used ONLY by the automated test suite. Nothing here is Oakcraft data.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LONG_TEXT = ("This ergonomic mesh office chair supports long working hours with an adjustable lumbar support, "
             "a class four gas lift, synchronised tilt with lock and padded armrests. ") * 12
DUP_TEXT = ("Medium back leatherette chair for office and home use with a sturdy nylon base, smooth castors "
            "and a comfortable cushioned seat that suits daily work. ") * 8


def page(title=None, meta=None, h1=("Heading",), body="", canonical=None, schema=None, extra_head="", viewport=True,
         robots=None, titles_extra=0):
    head = ""
    if viewport:
        head += '<meta name="viewport" content="width=device-width,initial-scale=1">'
    if title is not None:
        head += f"<title>{title}</title>"
    for _ in range(titles_extra):
        head += "<title>Extra title</title>"
    if meta is not None:
        head += f'<meta name="description" content="{meta}">'
    if canonical:
        head += f'<link rel="canonical" href="{canonical}">'
    if robots:
        head += f'<meta name="robots" content="{robots}">'
    for s in schema or []:
        head += f'<script type="application/ld+json">{s if isinstance(s, str) else json.dumps(s)}</script>'
    head += extra_head
    h = "".join(f"<h1>{x}</h1>" for x in h1)
    nav = ('<header><nav><a href="/">Home</a><a href="/collections/chairs">Chairs</a>'
           '<a href="/pages/about">About</a></nav></header>')
    return f"<!doctype html><html lang='en'><head>{head}</head><body>{nav}<main>{h}{body}</main><footer>Footer text</footer></body></html>"


def product_schema(name="Good Chair", with_offers=True):
    d = {"@context": "https://schema.org", "@type": "Product", "name": name, "image": "/img/chair.jpg",
         "brand": {"@type": "Brand", "name": "TestBrand"}}
    if with_offers:
        d["offers"] = {"@type": "Offer", "price": "9999", "priceCurrency": "INR", "availability": "https://schema.org/InStock"}
    return d


BREADCRUMB = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": []}


def build_routes(base: str) -> dict:
    good_meta = "Ergonomic mesh office chair with adjustable lumbar support, 4D arms and a class-4 gas lift. Free delivery across India."
    R: dict[str, tuple] = {}

    def html(path, body, status=200, headers=None):
        R[path] = (status, {"Content-Type": "text/html; charset=utf-8", **(headers or {})}, body)

    html("/", page("Test Store — Ergonomic Office Chairs Made in Delhi", good_meta, ("Find the right office chair",),
                   body=f"<p>{LONG_TEXT}</p><h2>Popular</h2>"
                        '<a href="/products/good-chair">Good</a> <a href="/products/no-title-chair">No title</a>'
                        '<a href="/old-page">Old</a> <a href="/missing-page">Missing</a>'
                        '<a href="/collections/chairs/products/good-chair">Nested</a>'
                        '<a href="/blogs/news/guide">Guide</a> <a href="/pages/canonical-broken">Canon</a>'
                        '<a href="/pages/invalid-schema">Schema</a> <a href="/products/dup-chair">Dup</a>'
                        f'<a href="http://127.0.0.2:{{port}}/gone">External</a>'
                        '<img src="/img/chair.jpg" alt="Black mesh office chair">',
                   canonical=base + "/"))
    html("/collections/chairs", page("Office Chairs Collection | Test Store Delhi", None, ("Office Chairs",),
                                     body='<p>Short intro.</p><a href="/products/good-chair">Good</a>'
                                          '<a href="/collections/chairs/products/no-title-chair">Nested</a>'
                                          '<a href="/collections/chairs?page=2">2</a>'
                                          '<a href="/collections/chairs?sort_by=price">Sort</a>'
                                          '<img src="/img/a.jpg"><img src="/img/b.jpg" alt="">',
                                     canonical=base + "/collections/chairs"))
    html("/collections/chairs?page=2", page("Office Chairs Collection | Test Store Delhi page 2", None, ("Office Chairs",),
                                             body="<p>Page two.</p>", canonical=base + "/collections/chairs"))
    html("/collections/chairs?sort_by=price", page("Sorted", None, ("Sorted",), body="<p>Sorted</p>",
                                                   canonical=base + "/collections/chairs"))
    html("/products/good-chair", page("Good Ergonomic Mesh Office Chair | Test Store", good_meta.replace("Free", "Fast"),
                                      ("Good Ergonomic Mesh Office Chair",),
                                      body=f"<p>{LONG_TEXT}</p><h2>Specifications</h2><p>Seat height 45–55 cm.</p>"
                                           '<img src="/img/chair.jpg" alt="Good chair front view">',
                                      canonical=base + "/products/good-chair", schema=[product_schema(), BREADCRUMB]))
    html("/products/no-title-chair", page(None, "Leatherette chair for office and home use with sturdy nylon base and smooth castors for daily work.",
                                          ("No Title Chair", "Second H1"),
                                          body=f"<p>{DUP_TEXT}</p><img src='/img/large.jpg' alt='Large photo'>"
                                               "<img src='http://127.0.0.1:9/insecure.jpg' alt='x'>",
                                          canonical=base + "/products/no-title-chair",
                                          schema=[product_schema("No Title", with_offers=False)]))
    html("/products/dup-chair", page("Duplicate Leatherette Office Chair | Test Store", "Leatherette chair for office and home use with sturdy nylon base and smooth castors for daily work.",
                                     ("Dup Chair",), body=f"<p>{DUP_TEXT}</p>", canonical=base + "/products/dup-chair",
                                     schema=[product_schema("Dup"), BREADCRUMB]))
    html("/products/Upper_Case_Chair", page("Upper Case Chair Model With Underscores | Test", good_meta, ("Upper",),
                                            body=f"<p>{LONG_TEXT}</p>", robots="noindex,follow",
                                            canonical=base + "/products/Upper_Case_Chair",
                                            schema=[product_schema("Upper"), BREADCRUMB]))
    html("/pages/about", page("About Test Store — Office Chair Manufacturer in Delhi Since 2017 With 100+ Team Members",
                              good_meta, (), body=f"<p>{LONG_TEXT}</p><p>Call +91 87005 40830 or contact@example.test</p>",
                              canonical="http://" + base.split("://", 1)[1] + "/pages/about"))
    html("/pages/orphan", page("Orphan Page Nobody Links To | Test Store Delhi", good_meta, ("Orphan",),
                               body=f"<p>{LONG_TEXT}</p>", canonical=base + "/pages/orphan"))
    html("/pages/invalid-schema", page("Invalid Schema Page Example | Test Store Delhi", good_meta, ("Schema",),
                                       body=f"<p>{LONG_TEXT}</p>", schema=['{"@type": "Organization", "name": }'],
                                       viewport=False, canonical=base + "/pages/invalid-schema"))
    html("/pages/canonical-broken", page("Canonical Broken Page Example | Test Store", good_meta, ("Canon",),
                                         body=f"<p>{LONG_TEXT}</p>", canonical=base + "/missing-page"))
    html("/pages/blocked", page("Blocked", good_meta, ("Blocked",), body="<p>blocked</p>"))
    html("/blogs/news/guide", page("How to Choose an Ergonomic Office Chair | Test Store", good_meta,
                                   ("How to choose an ergonomic office chair",), body=f"<p>{LONG_TEXT}</p><h2>Fit</h2>",
                                   canonical=base + "/blogs/news/guide",
                                   schema=[{"@context": "https://schema.org", "@type": "Article", "headline": "Guide"}]))
    R["/old-page"] = (301, {"Location": "/older-page"}, "")
    R["/older-page"] = (302, {"Location": "/pages/about"}, "")
    R["/missing-page"] = (404, {"Content-Type": "text/html"}, "<html><body>Not found</body></html>")
    R["/robots.txt"] = (200, {"Content-Type": "text/plain"},
                        f"User-agent: *\nDisallow: /cart\nDisallow: /pages/blocked\nSitemap: {base}/sitemap.xml\n")
    R["/sitemap.xml"] = (200, {"Content-Type": "application/xml"},
                         '<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                         f'<sitemap><loc>{base}/sitemap_pages.xml</loc></sitemap>'
                         f'<sitemap><loc>{base}/sitemap_products.xml</loc></sitemap>'
                         f'<sitemap><loc>{base}/sitemap_bad.xml</loc></sitemap></sitemapindex>')
    urls = lambda paths: "".join(f"<url><loc>{base}{p}</loc><lastmod>2026-12-01</lastmod></url>" for p in paths)
    R["/sitemap_pages.xml"] = (200, {"Content-Type": "application/xml"},
                               '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                               + urls(["/", "/pages/about", "/pages/orphan", "/pages/blocked", "/missing-page"]) + "</urlset>")
    R["/sitemap_products.xml"] = (200, {"Content-Type": "application/xml"},
                                  '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                  + urls(["/products/good-chair", "/products/no-title-chair", "/products/dup-chair",
                                          "/products/Upper_Case_Chair"]) + "</urlset>")
    R["/sitemap_bad.xml"] = (200, {"Content-Type": "application/xml"}, "<urlset><url><loc>broken")
    R["/img/chair.jpg"] = (200, {"Content-Type": "image/jpeg", "Content-Length": "40000"}, None)
    R["/img/a.jpg"] = (200, {"Content-Type": "image/jpeg", "Content-Length": "20000"}, None)
    R["/img/b.jpg"] = (200, {"Content-Type": "image/jpeg", "Content-Length": "20000"}, None)
    R["/img/large.jpg"] = (200, {"Content-Type": "image/jpeg", "Content-Length": str(512_000)}, None)
    return R


class _Handler(BaseHTTPRequestHandler):
    routes: dict = {}
    port = 0

    def log_message(self, *a):
        pass

    def _respond(self, with_body: bool):
        default = (404, {"Content-Type": "text/html"}, "<html>404</html>")
        route = self.routes.get(self.path) or self.routes.get(self.path.split("?")[0]) if "_oak_verify" in self.path \
            else self.routes.get(self.path)
        st, headers, body = route or default
        if body is None:  # binary placeholder (images)
            data = b"\0" * int(headers.get("Content-Length", "0"))
        else:
            data = body.replace("{port}", str(self.port)).encode()
        self.send_response(st)
        for k, v in headers.items():
            if k != "Content-Length":
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if with_body:
            self.wfile.write(data)

    def do_GET(self):
        self._respond(True)

    def do_HEAD(self):
        self._respond(False)


class _Gone(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_GET


def start_fixture_site() -> tuple[str, callable]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    _Handler.routes = build_routes(base)
    _Handler.port = port
    gone = ThreadingHTTPServer(("127.0.0.2", port), _Gone)  # "external" site that returns 404
    for s in (srv, gone):
        threading.Thread(target=s.serve_forever, daemon=True).start()

    def stop():
        srv.shutdown()
        gone.shutdown()
    return base + "/", stop
