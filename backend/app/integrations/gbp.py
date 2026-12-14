"""Google Business Profile (read-only): business information and reviews."""
from __future__ import annotations

import time

from ..errors import ProviderError
from .base import ProviderClient, load_credentials

STAR = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5}


class BusinessProfile(ProviderClient):
    provider = "gbp"

    def __init__(self, db, *, require_tested: bool = True):
        super().__init__(db)
        self.c = load_credentials(db, "gbp", require_tested=require_tested)
        self._token: tuple[str, float] | None = None

    def token(self) -> str:
        if self._token and self._token[1] > time.time() + 60:
            return self._token[0]
        r = self.request("POST", "https://oauth2.googleapis.com/token", endpoint_label="gbp/token", data={
            "client_id": self.c["client_id"], "client_secret": self.c["client_secret"],
            "refresh_token": self.c["refresh_token"], "grant_type": "refresh_token"})
        j = r.json()
        self._token = (j["access_token"], time.time() + int(j.get("expires_in", 3600)))
        return self._token[0]

    def _get(self, url: str, label: str, params: dict | None = None) -> dict:
        r = self.request("GET", url, params=params, endpoint_label=label,
                         headers={"Authorization": f"Bearer {self.token()}"})
        return r.json()

    def accounts(self) -> list[dict]:
        return self._get("https://mybusinessaccountmanagement.googleapis.com/v1/accounts", "gbp/accounts").get("accounts", [])

    def account_name(self) -> str:
        if self.c.get("account_name"):
            return self.c["account_name"]
        accs = self.accounts()
        if not accs:
            raise ProviderError("gbp", "No Business Profile accounts visible to this Google user.")
        return accs[0]["name"]

    def locations(self) -> list[dict]:
        j = self._get(f"https://mybusinessbusinessinformation.googleapis.com/v1/{self.account_name()}/locations",
                      "gbp/locations", params={"readMask": "name,title,phoneNumbers,storefrontAddress,websiteUri,categories",
                                               "pageSize": 100})
        return j.get("locations", [])

    def location_name(self) -> str:
        if self.c.get("location_name"):
            return self.c["location_name"]
        locs = self.locations()
        if not locs:
            raise ProviderError("gbp", "No locations found on the Business Profile account.")
        return locs[0]["name"]

    def location_info(self) -> dict:
        name = self.location_name()
        return self._get(f"https://mybusinessbusinessinformation.googleapis.com/v1/{name}", "gbp/location",
                         params={"readMask": "name,title,phoneNumbers,storefrontAddress,websiteUri,categories,regularHours"})

    def reviews(self, max_pages: int = 10) -> dict:
        loc = self.location_name().split("/")[-1]
        acc = self.account_name()
        url = f"https://mybusiness.googleapis.com/v4/{acc}/locations/{loc}/reviews"
        out, token, meta = [], None, {}
        for _ in range(max_pages):
            j = self._get(url, "gbp/reviews", params={"pageSize": 50, **({"pageToken": token} if token else {})})
            meta = {"average_rating": j.get("averageRating"), "total_reviews": j.get("totalReviewCount")}
            for rv in j.get("reviews", []):
                out.append({"review_id": rv.get("reviewId") or rv.get("name"), "rating": STAR.get(rv.get("starRating")),
                            "comment": rv.get("comment", ""), "author": (rv.get("reviewer") or {}).get("displayName", ""),
                            "created": rv.get("createTime", ""), "has_reply": bool(rv.get("reviewReply"))})
            token = j.get("nextPageToken")
            if not token:
                break
        return {**meta, "reviews": out}

    def test(self) -> str:
        acc = self.account_name()
        loc = self.location_name()
        return f"Business Profile OK — {acc}, {loc}."
