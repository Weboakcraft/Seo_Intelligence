"""DataForSEO v3 client: SERP rankings (Google organic + Maps), keyword metrics, competitor and backlink data.

All values returned here are THIRD-PARTY ESTIMATES (except SERP positions, which are observed results for a
given location/device at fetch time). The UI and reports label them accordingly.
"""
from __future__ import annotations

from typing import Any

from ..errors import ProviderError
from .base import ProviderClient, load_credentials

BASE = "https://api.dataforseo.com/v3"


def _domain_match(domain: str | None, target: str) -> bool:
    if not domain:
        return False
    d = domain.lower().removeprefix("www.")
    t = target.lower().removeprefix("www.")
    return d == t or d.endswith("." + t)


class DataForSEO(ProviderClient):
    provider = "dataforseo"
    timeout = 120.0

    def __init__(self, db, *, require_tested: bool = True):
        super().__init__(db)
        c = load_credentials(db, "dataforseo", require_tested=require_tested)
        self.auth = (c["login"], c["password"])

    # ------------------------------------------------------------------ core
    def _post(self, path: str, tasks: list[dict]) -> list[dict]:
        r = self.request("POST", f"{BASE}{path}", json=tasks, auth=self.auth, endpoint_label=f"dfs{path}",
                         units_fn=lambda resp: resp.json().get("cost", 0))
        return self._results(r.json(), path)

    def _get(self, path: str) -> list[dict]:
        r = self.request("GET", f"{BASE}{path}", auth=self.auth, endpoint_label=f"dfs{path}",
                         units_fn=lambda resp: resp.json().get("cost", 0))
        return self._results(r.json(), path)

    @staticmethod
    def _results(j: dict, path: str) -> list[dict]:
        if j.get("status_code") != 20000:
            raise ProviderError("dataforseo", f"{path}: {j.get('status_message', 'error')} ({j.get('status_code')})")
        out = []
        for t in j.get("tasks") or []:
            if t.get("status_code") != 20000:
                raise ProviderError("dataforseo", f"{path}: {t.get('status_message', 'task error')} ({t.get('status_code')})")
            out.extend(t.get("result") or [])
        return out

    def test(self) -> str:
        res = self._get("/appendix/user_data")
        money = (res[0] if res else {}).get("money", {})
        return f"DataForSEO OK — account balance ${money.get('balance', '?')}."

    # ------------------------------------------------------------------ SERP
    def serp_organic(self, keyword: str, *, location_name: str, language_code: str = "en", device: str = "desktop",
                     depth: int = 100) -> dict:
        res = self._post("/serp/google/organic/live/advanced", [{
            "keyword": keyword, "location_name": location_name, "language_code": language_code,
            "device": device, "depth": depth}])
        r0 = res[0] if res else {}
        organic = [i for i in (r0.get("items") or []) if i.get("type") == "organic"]
        features = sorted({i.get("type") for i in (r0.get("items") or []) if i.get("type") and i.get("type") != "organic"})
        return {"keyword": keyword, "check_url": r0.get("check_url"), "features": features,
                "organic": [{"position": i.get("rank_group"), "domain": i.get("domain"), "url": i.get("url"),
                             "title": i.get("title")} for i in organic]}

    @staticmethod
    def position_for(serp: dict, domain: str) -> tuple[int | None, str]:
        for item in serp.get("organic", []):
            if _domain_match(item.get("domain"), domain):
                return item.get("position"), item.get("url") or ""
        return None, ""

    def serp_maps(self, keyword: str, *, location_name: str, language_code: str = "en", depth: int = 20) -> list[dict]:
        res = self._post("/serp/google/maps/live/advanced", [{
            "keyword": keyword, "location_name": location_name, "language_code": language_code, "depth": depth}])
        items = (res[0] if res else {}).get("items") or []
        out = []
        for i in items:
            rating = i.get("rating") or {}
            out.append({"position": i.get("rank_group"), "title": i.get("title"), "domain": i.get("domain"),
                        "url": i.get("url"), "rating": rating.get("value"), "reviews": rating.get("votes_count"),
                        "category": i.get("category"), "address": i.get("address"), "phone": i.get("phone")})
        return out

    def locations(self, country_iso: str = "in", query: str = "") -> list[dict]:
        res = self._get(f"/serp/google/locations/{country_iso.lower()}")
        q = query.lower()
        rows = [{"location_code": r.get("location_code"), "location_name": r.get("location_name"),
                 "location_type": r.get("location_type")} for r in res]
        return [r for r in rows if q in (r["location_name"] or "").lower()][:100] if q else rows[:200]

    # ------------------------------------------------------------------ keywords
    def search_volume(self, keywords: list[str], *, location_code: int, language_code: str = "en") -> dict[str, dict]:
        out: dict[str, dict] = {}
        for i in range(0, len(keywords), 700):
            chunk = keywords[i:i + 700]
            res = self._post("/keywords_data/google_ads/search_volume/live", [{
                "keywords": chunk, "location_code": location_code, "language_code": language_code}])
            for r in res:
                out[r.get("keyword", "").lower()] = {
                    "search_volume": r.get("search_volume"), "cpc": r.get("cpc"),
                    "competition": r.get("competition"), "competition_index": r.get("competition_index"),
                    "monthly": r.get("monthly_searches") or []}
        return out

    def keyword_difficulty(self, keywords: list[str], *, location_code: int, language_code: str = "en") -> dict[str, float]:
        out: dict[str, float] = {}
        for i in range(0, len(keywords), 1000):
            res = self._post("/dataforseo_labs/google/bulk_keyword_difficulty/live", [{
                "keywords": keywords[i:i + 1000], "location_code": location_code, "language_code": language_code}])
            for r in res:
                for it in r.get("items") or []:
                    if it.get("keyword_difficulty") is not None:
                        out[it["keyword"].lower()] = it["keyword_difficulty"]
        return out

    def search_intent(self, keywords: list[str], *, language_code: str = "en") -> dict[str, str]:
        out: dict[str, str] = {}
        for i in range(0, len(keywords), 1000):
            res = self._post("/dataforseo_labs/google/search_intent/live", [{
                "keywords": keywords[i:i + 1000], "language_code": language_code}])
            for r in res:
                for it in r.get("items") or []:
                    label = (it.get("keyword_intent") or {}).get("label")
                    if label:
                        out[it["keyword"].lower()] = label
        return out

    def keyword_suggestions(self, seed: str, *, location_code: int, language_code: str = "en", limit: int = 100) -> list[dict]:
        res = self._post("/dataforseo_labs/google/keyword_suggestions/live", [{
            "keyword": seed, "location_code": location_code, "language_code": language_code,
            "limit": limit, "include_seed_keyword": True}])
        out = []
        for r in res:
            for it in r.get("items") or []:
                ki = it.get("keyword_info") or {}
                kp = it.get("keyword_properties") or {}
                si = it.get("search_intent_info") or {}
                out.append({"keyword": it.get("keyword"), "search_volume": ki.get("search_volume"), "cpc": ki.get("cpc"),
                            "competition": ki.get("competition_level"), "keyword_difficulty": kp.get("keyword_difficulty"),
                            "intent": si.get("main_intent")})
        return out

    # ------------------------------------------------------------------ domains / competitors
    def domain_overview(self, target: str, *, location_code: int, language_code: str = "en") -> dict:
        res = self._post("/dataforseo_labs/google/domain_rank_overview/live", [{
            "target": target, "location_code": location_code, "language_code": language_code}])
        items = (res[0] if res else {}).get("items") or []
        org = ((items[0] if items else {}).get("metrics") or {}).get("organic") or {}
        return {"organic_keywords": org.get("count"), "estimated_traffic": org.get("etv"),
                "top3": (org.get("pos_1") or 0) + (org.get("pos_2_3") or 0) if org else None,
                "top10": sum(org.get(k) or 0 for k in ("pos_1", "pos_2_3", "pos_4_10")) if org else None,
                "top20": sum(org.get(k) or 0 for k in ("pos_1", "pos_2_3", "pos_4_10", "pos_11_20")) if org else None,
                "top100": org.get("count")}

    def ranked_keywords(self, target: str, *, location_code: int, language_code: str = "en", limit: int = 1000) -> list[dict]:
        res = self._post("/dataforseo_labs/google/ranked_keywords/live", [{
            "target": target, "location_code": location_code, "language_code": language_code, "limit": limit,
            "order_by": ["keyword_data.keyword_info.search_volume,desc"]}])
        out = []
        for r in res:
            for it in r.get("items") or []:
                kd = it.get("keyword_data") or {}
                ki = kd.get("keyword_info") or {}
                serp = ((it.get("ranked_serp_element") or {}).get("serp_item") or {})
                out.append({"keyword": kd.get("keyword"), "search_volume": ki.get("search_volume"), "cpc": ki.get("cpc"),
                            "keyword_difficulty": (kd.get("keyword_properties") or {}).get("keyword_difficulty"),
                            "position": serp.get("rank_group"), "url": serp.get("url"), "etv": serp.get("etv")})
        return out

    def relevant_pages(self, target: str, *, location_code: int, language_code: str = "en", limit: int = 50) -> list[dict]:
        res = self._post("/dataforseo_labs/google/relevant_pages/live", [{
            "target": target, "location_code": location_code, "language_code": language_code, "limit": limit}])
        out = []
        for r in res:
            for it in r.get("items") or []:
                org = (it.get("metrics") or {}).get("organic") or {}
                out.append({"url": it.get("page_address"), "estimated_traffic": org.get("etv"),
                            "keywords": org.get("count")})
        return out

    # ------------------------------------------------------------------ backlinks
    def backlinks_summary(self, target: str) -> dict:
        res = self._post("/backlinks/summary/live", [{"target": target, "include_subdomains": True}])
        r = res[0] if res else {}
        keys = ("backlinks", "referring_domains", "referring_main_domains", "referring_ips", "rank",
                "backlinks_spam_score", "broken_backlinks", "referring_domains_nofollow", "crawled_pages")
        return {k: r.get(k) for k in keys}

    def backlinks(self, target: str, *, limit: int = 1000) -> list[dict]:
        res = self._post("/backlinks/backlinks/live", [{"target": target, "mode": "as_is", "limit": limit,
                                                        "include_subdomains": True, "order_by": ["rank,desc"]}])
        out = []
        for r in res:
            for it in r.get("items") or []:
                out.append({"source_url": it.get("url_from"), "target_url": it.get("url_to"),
                            "domain_from": it.get("domain_from"), "anchor": it.get("anchor") or "",
                            "dofollow": bool(it.get("dofollow")), "domain_rank": it.get("domain_from_rank"),
                            "spam_score": it.get("backlink_spam_score"), "first_seen": it.get("first_seen") or "",
                            "last_seen": it.get("last_seen") or "", "is_new": bool(it.get("is_new")),
                            "is_lost": bool(it.get("is_lost"))})
        return out

    def referring_domains(self, target: str, *, limit: int = 1000) -> list[dict]:
        res = self._post("/backlinks/referring_domains/live", [{"target": target, "limit": limit,
                                                                "order_by": ["rank,desc"]}])
        out = []
        for r in res:
            for it in r.get("items") or []:
                out.append({"domain": it.get("domain"), "rank": it.get("rank"), "backlinks": it.get("backlinks"),
                            "first_seen": it.get("first_seen"), "spam_score": it.get("backlinks_spam_score")})
        return out

    def anchors(self, target: str, *, limit: int = 200) -> list[dict]:
        res = self._post("/backlinks/anchors/live", [{"target": target, "limit": limit, "order_by": ["backlinks,desc"]}])
        out = []
        for r in res:
            for it in r.get("items") or []:
                out.append({"anchor": it.get("anchor") or "", "backlinks": it.get("backlinks"),
                            "referring_domains": it.get("referring_domains")})
        return out


def as_dict(obj: Any) -> Any:
    return obj
