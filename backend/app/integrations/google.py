"""Google Search Console and Google Analytics 4 Data API clients (service-account auth)."""
from __future__ import annotations

import json
import threading
import time
from datetime import date
from urllib.parse import quote

import jwt

from ..errors import BadInput, NotConnected, ProviderError
from ..settings_store import get_setting
from .base import ProviderClient, load_credentials

TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPE_GSC = "https://www.googleapis.com/auth/webmasters.readonly"
SCOPE_GA = "https://www.googleapis.com/auth/analytics.readonly"

_token_cache: dict[tuple[str, str], tuple[str, float]] = {}
_lock = threading.Lock()


def parse_service_account(raw: str) -> dict:
    try:
        sa = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        raise BadInput("Service account key is not valid JSON.")
    for k in ("client_email", "private_key"):
        if not sa.get(k):
            raise BadInput(f"Service account JSON is missing '{k}'.")
    return sa


class GoogleClient(ProviderClient):
    provider = "google"
    scope = SCOPE_GSC

    service = "gsc"

    def __init__(self, db, *, require_tested: bool = True):
        super().__init__(db)
        creds = load_credentials(db, "google", require_tested=require_tested, service=self.service)
        self.sa = parse_service_account(creds.get("service_account_json", ""))

    def access_token(self) -> str:
        key = (self.sa["client_email"], self.scope)
        with _lock:
            cached = _token_cache.get(key)
            if cached and cached[1] - 60 > time.time():
                return cached[0]
        now = int(time.time())
        assertion = jwt.encode({"iss": self.sa["client_email"], "scope": self.scope, "aud": self.sa.get("token_uri", TOKEN_URI),
                                "iat": now, "exp": now + 3600}, self.sa["private_key"], algorithm="RS256")
        resp = self.request("POST", self.sa.get("token_uri", TOKEN_URI), endpoint_label="oauth2/token",
                            data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion})
        tok = resp.json()
        with _lock:
            _token_cache[key] = (tok["access_token"], time.time() + int(tok.get("expires_in", 3600)))
        return tok["access_token"]

    def authed(self, method: str, url: str, **kw):
        headers = kw.pop("headers", {})
        headers["Authorization"] = f"Bearer {self.access_token()}"
        return self.request(method, url, headers=headers, **kw)


# --------------------------------------------------------------------------- Search Console
class SearchConsole(GoogleClient):
    provider = "google_gsc"
    service = "gsc"
    scope = SCOPE_GSC
    BASE = "https://www.googleapis.com/webmasters/v3"

    def __init__(self, db, *, require_tested: bool = True, property_url: str | None = None):
        super().__init__(db, require_tested=require_tested)
        self.property = property_url or get_setting(db, "gsc_property")
        if not self.property:
            raise NotConnected("gsc", "Search Console property is not set (Settings → Site → GSC property).")

    def list_sites(self) -> list[dict]:
        r = self.authed("GET", f"{self.BASE}/sites", endpoint_label="gsc/sites")
        return r.json().get("siteEntry", [])

    def query(self, start: date, end: date, dimensions: list[str] | None = None, *, row_limit: int = 25000,
              max_rows: int = 50000, filters: list[dict] | None = None, data_state: str = "final",
              search_type: str = "web") -> list[dict]:
        url = f"{self.BASE}/sites/{quote(self.property, safe='')}/searchAnalytics/query"
        rows: list[dict] = []
        start_row = 0
        while True:
            body = {"startDate": start.isoformat(), "endDate": end.isoformat(), "dimensions": dimensions or [],
                    "rowLimit": min(row_limit, 25000), "startRow": start_row, "type": search_type,
                    "dataState": data_state}
            if filters:
                body["dimensionFilterGroups"] = [{"filters": filters}]
            r = self.authed("POST", url, json=body, endpoint_label="gsc/searchAnalytics")
            batch = r.json().get("rows", [])
            for row in batch:
                keys = row.get("keys", [])
                rec = {d: keys[i] if i < len(keys) else None for i, d in enumerate(dimensions or [])}
                rec.update(clicks=row.get("clicks", 0), impressions=row.get("impressions", 0),
                           ctr=row.get("ctr", 0.0), position=row.get("position", 0.0))
                rows.append(rec)
            if len(batch) < body["rowLimit"] or len(rows) >= max_rows or not dimensions:
                break
            start_row += len(batch)
        return rows

    def sitemaps(self) -> list[dict]:
        r = self.authed("GET", f"{self.BASE}/sites/{quote(self.property, safe='')}/sitemaps", endpoint_label="gsc/sitemaps")
        return r.json().get("sitemap", [])

    def inspect(self, url: str) -> dict:
        r = self.authed("POST", "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
                        json={"inspectionUrl": url, "siteUrl": self.property, "languageCode": "en-IN"},
                        endpoint_label="gsc/urlInspection")
        res = r.json().get("inspectionResult", {})
        idx = res.get("indexStatusResult", {})
        return {"verdict": idx.get("verdict", ""), "coverage_state": idx.get("coverageState", ""),
                "indexing_state": idx.get("indexingState", ""), "robots_txt_state": idx.get("robotsTxtState", ""),
                "page_fetch_state": idx.get("pageFetchState", ""), "google_canonical": idx.get("googleCanonical", ""),
                "user_canonical": idx.get("userCanonical", ""), "last_crawl_time": idx.get("lastCrawlTime", ""),
                "raw": res}

    def test(self) -> str:
        sites = self.list_sites()
        match = [s for s in sites if s.get("siteUrl") == self.property]
        if not match:
            listed = ", ".join(s.get("siteUrl", "") for s in sites) or "none"
            raise ProviderError("google_gsc", f"Service account cannot see property '{self.property}'. "
                                              f"Properties it can see: {listed}.")
        perm = match[0].get("permissionLevel", "")
        if perm == "siteUnverifiedUser":
            raise ProviderError("google_gsc", "Service account is listed but not verified for this property.")
        return f"Search Console OK — property {self.property} ({perm})."


# --------------------------------------------------------------------------- GA4 Data API
class Analytics4(GoogleClient):
    provider = "google_ga4"
    service = "ga4"
    scope = SCOPE_GA
    BASE = "https://analyticsdata.googleapis.com/v1beta"

    def __init__(self, db, *, require_tested: bool = True, property_id: str | None = None):
        super().__init__(db, require_tested=require_tested)
        pid = (property_id or get_setting(db, "ga4_property_id") or "").strip()
        if not pid:
            raise NotConnected("ga4", "GA4 property ID is not set (Settings → Site → GA4 property ID).")
        self.property = pid if pid.startswith("properties/") else f"properties/{pid}"

    def run_report(self, start: date, end: date, dimensions: list[str], metrics: list[str], *,
                   dimension_filter: dict | None = None, limit: int = 10000, order_by_metric: str | None = None) -> list[dict]:
        body: dict = {"dateRanges": [{"startDate": start.isoformat(), "endDate": end.isoformat()}],
                      "dimensions": [{"name": d} for d in dimensions], "metrics": [{"name": m} for m in metrics],
                      "limit": limit, "keepEmptyRows": False}
        if dimension_filter:
            body["dimensionFilter"] = dimension_filter
        if order_by_metric:
            body["orderBys"] = [{"metric": {"metricName": order_by_metric}, "desc": True}]
        r = self.authed("POST", f"{self.BASE}/{self.property}:runReport", json=body, endpoint_label="ga4/runReport")
        j = r.json()
        dims = [h["name"] for h in j.get("dimensionHeaders", [])]
        mets = [h["name"] for h in j.get("metricHeaders", [])]
        out = []
        for row in j.get("rows", []):
            rec = {d: row["dimensionValues"][i]["value"] for i, d in enumerate(dims)}
            for i, m in enumerate(mets):
                v = row["metricValues"][i]["value"]
                try:
                    rec[m] = float(v) if "." in v else int(v)
                except ValueError:
                    rec[m] = v
            out.append(rec)
        return out

    def key_event_metric(self) -> str:
        """GA4 renamed 'conversions' to 'keyEvents' in 2024; use whichever the property accepts."""
        return "keyEvents"

    def run_report_conv(self, start, end, dimensions, metrics, **kw):
        try:
            return self.run_report(start, end, dimensions, metrics, **kw)
        except ProviderError as e:
            if "keyEvents" in metrics and ("keyEvents" in str(e) or e.status == 400):
                metrics = ["conversions" if m == "keyEvents" else m for m in metrics]
                rows = self.run_report(start, end, dimensions, metrics, **kw)
                for r in rows:
                    r["keyEvents"] = r.pop("conversions", 0)
                return rows
            raise

    def test(self) -> str:
        today = date.today()
        rows = self.run_report(today.replace(day=1) if today.day > 1 else today, today, [], ["activeUsers"], limit=1)
        users = rows[0]["activeUsers"] if rows else 0
        return f"GA4 OK — {self.property} responded (active users this month so far: {users})."


ORGANIC_FILTER = {"filter": {"fieldName": "sessionDefaultChannelGroup",
                             "stringFilter": {"matchType": "EXACT", "value": "Organic Search"}}}
