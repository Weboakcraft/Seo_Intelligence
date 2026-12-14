"""Shopify Admin GraphQL — read resources by handle and (only after admin approval) update SEO title and
meta description via the standard `global.title_tag` / `global.description_tag` metafields.

Nothing else on the store can be changed through this module: no products, prices, themes, redirects,
robots.txt or deletions.
"""
from __future__ import annotations

from urllib.parse import urlparse

from ..errors import BadInput, ProviderError
from .base import ProviderClient, load_credentials

RESOURCE_QUERIES = {
    "product": ("products", "Product"),
    "collection": ("collections", "Collection"),
    "page": ("pages", "Page"),
    "article": ("articles", "Article"),
}


def resource_from_url(url: str) -> tuple[str, str]:
    """Map a storefront URL to (resource type, handle)."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    if len(parts) >= 2 and parts[-2] == "products":
        return "product", parts[-1]
    if len(parts) == 2 and parts[0] == "collections":
        return "collection", parts[1]
    if len(parts) == 2 and parts[0] == "pages":
        return "page", parts[1]
    if len(parts) == 3 and parts[0] == "blogs":
        return "article", parts[2]
    raise BadInput("This URL is not a Shopify product, collection, page or blog article URL.")


class Shopify(ProviderClient):
    provider = "shopify"

    def __init__(self, db, *, require_tested: bool = True):
        super().__init__(db)
        c = load_credentials(db, "shopify", require_tested=require_tested)
        shop = c["shop_domain"].strip().replace("https://", "").rstrip("/")
        if not shop.endswith(".myshopify.com"):
            raise BadInput("Shop domain must be the xxxx.myshopify.com domain.")
        self.endpoint = f"https://{shop}/admin/api/{c.get('api_version') or '2026-10'}/graphql.json"
        self.token = c["admin_token"]

    def gql(self, query: str, variables: dict | None = None) -> dict:
        r = self.request("POST", self.endpoint, endpoint_label="shopify/graphql",
                         headers={"X-Shopify-Access-Token": self.token, "Content-Type": "application/json"},
                         json={"query": query, "variables": variables or {}})
        j = r.json()
        if j.get("errors"):
            raise ProviderError("shopify", str(j["errors"])[:500])
        return j.get("data") or {}

    def scopes(self) -> list[str]:
        d = self.gql("{ currentAppInstallation { accessScopes { handle } } }")
        return [s["handle"] for s in d["currentAppInstallation"]["accessScopes"]]

    def test(self) -> str:
        d = self.gql("{ shop { name myshopifyDomain } }")
        sc = self.scopes()
        can_write = {"write_products", "write_content"} & set(sc)
        return (f"Shopify OK — {d['shop']['name']} ({d['shop']['myshopifyDomain']}). Scopes: {', '.join(sc)}. "
                f"{'Write scopes present (publishing still needs CMS_PUBLISH_ENABLED and admin approval).' if can_write else 'Read-only.'}")

    def find(self, resource: str, handle: str) -> dict:
        conn, _ = RESOURCE_QUERIES[resource]
        title_field = "title"
        q = f"""query($q: String!) {{ {conn}(first: 1, query: $q) {{ nodes {{ id {title_field} handle
              seoTitle: metafield(namespace: "global", key: "title_tag") {{ value }}
              seoDesc: metafield(namespace: "global", key: "description_tag") {{ value }} }} }} }}"""
        d = self.gql(q, {"q": f"handle:{handle}"})
        nodes = d[conn]["nodes"]
        if not nodes:
            raise ProviderError("shopify", f"No {resource} with handle '{handle}'.")
        n = nodes[0]
        return {"id": n["id"], "title": n.get("title"), "handle": n["handle"],
                "seo_title": (n.get("seoTitle") or {}).get("value"), "seo_description": (n.get("seoDesc") or {}).get("value")}

    def set_seo(self, owner_id: str, title: str | None, description: str | None) -> list[dict]:
        mf = []
        if title:
            mf.append({"ownerId": owner_id, "namespace": "global", "key": "title_tag",
                       "type": "single_line_text_field", "value": title})
        if description:
            mf.append({"ownerId": owner_id, "namespace": "global", "key": "description_tag",
                       "type": "single_line_text_field", "value": description})
        if not mf:
            raise BadInput("Nothing to publish.")
        d = self.gql("""mutation($m: [MetafieldsSetInput!]!) { metafieldsSet(metafields: $m) {
                         metafields { key value } userErrors { field message } } }""", {"m": mf})
        errs = d["metafieldsSet"]["userErrors"]
        if errs:
            raise ProviderError("shopify", "; ".join(e["message"] for e in errs))
        return d["metafieldsSet"]["metafields"]
