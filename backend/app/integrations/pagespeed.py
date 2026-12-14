"""PageSpeed Insights v5 (Lighthouse lab data + Chrome UX Report field data / Core Web Vitals)."""
from __future__ import annotations

from ..models import Credential
from ..security import decrypt_json
from .base import ProviderClient

PSI_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
LAB_AUDITS = {
    "largest-contentful-paint": "lcp_ms", "cumulative-layout-shift": "cls", "total-blocking-time": "tbt_ms",
    "first-contentful-paint": "fcp_ms", "speed-index": "speed_index_ms", "server-response-time": "ttfb_ms",
    "interactive": "tti_ms",
}
FIELD_METRICS = {
    "LARGEST_CONTENTFUL_PAINT_MS": "lcp_ms", "CUMULATIVE_LAYOUT_SHIFT_SCORE": "cls",
    "INTERACTION_TO_NEXT_PAINT": "inp_ms", "FIRST_CONTENTFUL_PAINT_MS": "fcp_ms",
    "EXPERIMENTAL_TIME_TO_FIRST_BYTE": "ttfb_ms",
}


class PageSpeed(ProviderClient):
    """Works without a key at a low quota; with a tested key when one is saved."""
    provider = "pagespeed"
    timeout = 120.0
    max_attempts = 2

    def __init__(self, db):
        super().__init__(db)
        cred = db.query(Credential).filter_by(provider="pagespeed").first()
        self.api_key = decrypt_json(cred.data_encrypted).get("api_key") if cred else None

    def run(self, url: str, strategy: str = "mobile") -> dict:
        params = [("url", url), ("strategy", strategy)] + [("category", c) for c in
                                                            ("performance", "seo", "accessibility", "best-practices")]
        if self.api_key:
            params.append(("key", self.api_key))
        r = self.request("GET", PSI_URL, params=params, endpoint_label=f"psi/{strategy}")
        return parse_psi(r.json())

    def test(self, url: str) -> str:
        res = self.run(url, "mobile")
        return f"PageSpeed OK — mobile performance {res['performance']} for {url}."


def _score(cats: dict, key: str) -> int | None:
    v = (cats.get(key) or {}).get("score")
    return None if v is None else round(v * 100)


def parse_psi(j: dict) -> dict:
    lh = j.get("lighthouseResult", {})
    cats = lh.get("categories", {})
    audits = lh.get("audits", {})
    lab = {}
    for aid, key in LAB_AUDITS.items():
        a = audits.get(aid)
        if a and a.get("numericValue") is not None:
            lab[key] = round(a["numericValue"], 3 if key == "cls" else 0)
    field: dict = {}
    for scope in ("loadingExperience", "originLoadingExperience"):
        le = j.get(scope) or {}
        metrics = le.get("metrics") or {}
        if not metrics:
            continue
        block = {"overall": le.get("overall_category")}
        for m, key in FIELD_METRICS.items():
            if m in metrics:
                pct = metrics[m].get("percentile")
                if key == "cls" and pct is not None:
                    pct = pct / 100.0  # CrUX reports CLS x100
                block[key] = {"p75": pct, "category": metrics[m].get("category")}
        field["page" if scope == "loadingExperience" else "origin"] = block
    failing = []
    for cat_key in ("performance", "seo", "accessibility", "best-practices"):
        for ref in (cats.get(cat_key) or {}).get("auditRefs", []):
            a = audits.get(ref.get("id"), {})
            sc = a.get("score")
            if sc is not None and sc < 0.9 and a.get("scoreDisplayMode") not in ("informative", "notApplicable", "manual"):
                failing.append({"id": ref["id"], "category": cat_key, "title": a.get("title", ""),
                                "score": sc, "display": a.get("displayValue", "")})
    return {"url": lh.get("finalDisplayedUrl") or lh.get("requestedUrl") or j.get("id", ""),
            "performance": _score(cats, "performance"), "seo": _score(cats, "seo"),
            "accessibility": _score(cats, "accessibility"), "best_practices": _score(cats, "best-practices"),
            "lab": lab, "field": field, "failing_audits": failing[:40]}
