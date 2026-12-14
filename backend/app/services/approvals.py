"""STRICT APPROVAL MODE.

Rules enforced here (and nowhere bypassed):
  * The AI and the scheduler may only CREATE proposals. They never approve or implement.
  * An approval is bound to one proposal version + content hash. Any edit creates a new version and voids it.
  * High-risk changes need a separate typed confirmation after approval, for the same version.
  * Only SEO title / meta description can be written through an API (Shopify metafields), and only when the
    server has CMS_PUBLISH_ENABLED=true, Shopify is connected, and the steps above are complete.
  * Everything else produces an implementation package for a human to apply.
  * Nothing is reported as done until the live page has been checked ('Verified').
"""
from __future__ import annotations

import hashlib
import html as htmllib
import json
import re
from datetime import timedelta
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import BadInput, Conflict, Forbidden, NotFound
from ..models import ChangeEvent, ChangeProposal, utcnow
from ..settings_store import assert_own_site, site_url

RISK_BY_TYPE = {
    "seo_title": "low", "meta_description": "low", "alt_text": "low", "h1": "medium", "content": "medium",
    "schema": "medium", "internal_link": "medium", "other": "medium", "canonical": "high", "noindex": "high",
    "redirect": "high", "url_change": "high", "disavow": "high", "robots": "critical", "sitemap": "critical",
}
RISK_ORDER = ["low", "medium", "high", "critical"]
HIGH_RISK = {"high", "critical"}
API_IMPLEMENTABLE = {"seo_title", "meta_description"}
RISK_TEXT = {
    "seo_title": "Low: changes the Google result title only. Rankings for words dropped from the old title can shift — "
                 "watch clicks for this page for 2–4 weeks.",
    "meta_description": "Low: changes the search snippet only; no ranking risk. Google may still rewrite snippets.",
    "alt_text": "Low: accessibility text only.",
    "h1": "Medium: changes the visible page heading; check it still reads well with the design.",
    "content": "Medium: changes visible page content. Check facts (prices, specs, warranty) before publishing.",
    "schema": "Medium: wrong structured data can cause Search Console errors or rich-result loss. Validate with "
              "Google's Rich Results Test before and after.",
    "internal_link": "Medium: check the new link target is the right page.",
    "canonical": "High: a wrong canonical can remove this page from Google.",
    "noindex": "High: a wrong noindex removes pages from Google.",
    "redirect": "High: wrong redirects can create loops or send visitors and rankings to the wrong page.",
    "url_change": "High: changing a URL loses rankings unless a 301 redirect is added at the same time.",
    "robots": "Critical: a wrong robots.txt rule can block Google from the whole site.",
    "sitemap": "Critical: sitemap mistakes can hide pages from Google.",
    "disavow": "High: disavowing good links can lower rankings. Only disavow clear spam with evidence; the file is "
               "uploaded by a person in Google's Disavow tool — never automatically.",
    "other": "Medium: review carefully before applying.",
}
OPEN_APPROVAL = {"Pending", "Saved for Later", "Revision Requested"}
FINAL_IMPL = {"Implemented", "Verified"}


def overall_state(p: ChangeProposal) -> str:
    """The single lifecycle state from the spec: Pending, Approved, Rejected, In Progress, Implemented, Failed, Verified."""
    if p.implementation_status == "Verified":
        return "Verified"
    if p.implementation_status == "Implemented":
        return "Implemented"
    if p.implementation_status == "Failed":
        return "Failed"
    if p.implementation_status in ("In Progress", "Manual Action Required"):
        return "In Progress"
    if p.approval_status == "Approved":
        return "Approved"
    if p.approval_status == "Rejected":
        return "Rejected"
    return "Pending"


def compute_hash(change_type: str, url: str, selector: str, proposed: str) -> str:
    return hashlib.sha256(json.dumps([change_type, url, selector, proposed], ensure_ascii=False).encode()).hexdigest()


def _event(db: Session, p: ChangeProposal, actor: str, event: str, **detail) -> None:
    db.add(ChangeEvent(proposal_id=p.id, actor=actor, event=event, version=p.version,
                       proposed_value=p.proposed_value, detail=detail))


def _implementation_method(change_type: str, url: str) -> str:
    if change_type not in API_IMPLEMENTABLE:
        return "manual"
    try:
        from ..integrations.shopify import resource_from_url
        resource_from_url(url)
        return "shopify_api"
    except Exception:
        return "manual"  # e.g. home page title lives in Online Store → Preferences


def create_proposal(db: Session, *, category: str, change_type: str, url: str, existing_value: str,
                    proposed_value: str, reason: str, seo_benefit: str, priority: str = "Medium",
                    source: str = "audit", source_ref: str = "", author: str = "ai", created_by: str = "system",
                    target_selector: str = "", risk_level: str | None = None, dedupe_key: str | None = None,
                    potential_risk: str | None = None) -> ChangeProposal:
    if change_type not in RISK_BY_TYPE:
        raise BadInput(f"Unknown change type {change_type}")
    if change_type != "disavow":
        assert_own_site(url)
    if not (proposed_value or "").strip():
        raise BadInput("Proposed value is empty.")
    if dedupe_key:
        existing = db.query(ChangeProposal).filter_by(dedupe_key=dedupe_key).first()
        if existing:
            return existing
    base_risk = RISK_BY_TYPE[change_type]
    risk = max([base_risk, risk_level or "low"], key=RISK_ORDER.index)
    p = ChangeProposal(change_code="TMP", dedupe_key=dedupe_key, category=category, change_type=change_type,
                       url=url, target_selector=target_selector, existing_value=existing_value or "",
                       proposed_value=proposed_value.strip(), reason=reason, seo_benefit=seo_benefit,
                       potential_risk=potential_risk or RISK_TEXT.get(change_type, RISK_TEXT["other"]),
                       risk_level=risk, priority=priority, source=source, source_ref=source_ref, author=author,
                       created_by=created_by, implementation_method=_implementation_method(change_type, url))
    p.content_hash = compute_hash(change_type, url, target_selector, p.proposed_value)
    db.add(p)
    db.flush()
    p.change_code = f"CHG-{p.id:05d}"
    _event(db, p, created_by, "created", author=author, source=source, source_ref=source_ref)
    db.commit()
    return p


def get_proposal(db: Session, pid: int) -> ChangeProposal:
    p = db.get(ChangeProposal, pid)
    if not p:
        raise NotFound("Proposal not found.")
    return p


def edit_proposal(db: Session, p: ChangeProposal, actor: str, *, proposed_value: str, reason: str | None = None,
                  note: str = "", author: str = "user") -> ChangeProposal:
    if p.implementation_status in FINAL_IMPL | {"In Progress"}:
        raise Conflict("This change is already being implemented or is live. Create a new proposal instead.")
    if not proposed_value.strip():
        raise BadInput("Proposed value is empty.")
    voided = p.approval_status == "Approved"
    p.version += 1
    p.proposed_value = proposed_value.strip()
    if reason:
        p.reason = reason
    p.author = author
    p.content_hash = compute_hash(p.change_type, p.url, p.target_selector, p.proposed_value)
    p.approval_status = "Pending"
    p.implementation_status = "Not Started"
    p.approved_version = None
    p.approved_hash = ""
    p.approved_value = ""
    p.approved_by = ""
    p.approved_at = None
    p.high_risk_confirmed_by = ""
    p.high_risk_confirmed_at = None
    p.updated_at = utcnow()
    _event(db, p, actor, "edited", note=note, previous_approval_voided=voided)
    db.commit()
    return p


def approve(db: Session, p: ChangeProposal, actor: str, *, version: int, content_hash: str, note: str = "") -> ChangeProposal:
    if p.approval_status == "Approved" and p.approved_hash == p.content_hash:
        raise Conflict("Already approved.")
    if p.implementation_status in FINAL_IMPL:
        raise Conflict("This change is already live.")
    if version != p.version or content_hash != p.content_hash:
        raise Conflict("The proposal changed since you opened it. Review the latest version and approve again.",
                       detail={"current_version": p.version, "current_hash": p.content_hash})
    p.approval_status = "Approved"
    p.approved_version = p.version
    p.approved_hash = p.content_hash
    p.approved_value = p.proposed_value
    p.approved_by = actor
    p.approved_at = utcnow()
    p.updated_at = utcnow()
    _event(db, p, actor, "approved", note=note, approved_hash=p.content_hash,
           needs_high_risk_confirmation=p.risk_level in HIGH_RISK)
    db.commit()
    return p


def reject(db: Session, p: ChangeProposal, actor: str, reason: str = "") -> ChangeProposal:
    if p.implementation_status in FINAL_IMPL | {"In Progress"}:
        raise Conflict("Cannot reject a change that is being implemented or is live.")
    p.approval_status = "Rejected"
    p.updated_at = utcnow()
    _event(db, p, actor, "rejected", reason=reason)
    db.commit()
    return p


def save_for_later(db: Session, p: ChangeProposal, actor: str, note: str = "") -> ChangeProposal:
    if p.approval_status not in OPEN_APPROVAL:
        raise Conflict("Only pending proposals can be saved for later.")
    p.approval_status = "Saved for Later"
    p.updated_at = utcnow()
    _event(db, p, actor, "saved_for_later", note=note)
    db.commit()
    return p


def request_revision(db: Session, p: ChangeProposal, actor: str, instructions: str) -> ChangeProposal:
    """Ask Claude for a new version. If Claude is unavailable, the request is recorded and stays open."""
    if p.implementation_status in FINAL_IMPL | {"In Progress"}:
        raise Conflict("This change is already being implemented or is live.")
    _event(db, p, actor, "revision_requested", instructions=instructions)
    p.approval_status = "Revision Requested"
    db.commit()
    from ..integrations.base import is_connected
    if not is_connected(db, "claude"):
        _event(db, p, "system", "revision_pending", note="Claude API not connected — revise manually with Edit.")
        db.commit()
        return p
    from .fixes import ai_revise
    new_value = ai_revise(db, p, instructions)
    return edit_proposal(db, p, "ai", proposed_value=new_value, note=f"AI revision requested by {actor}: {instructions}",
                         author="ai")


def confirm_high_risk(db: Session, p: ChangeProposal, actor: str, typed: str) -> ChangeProposal:
    if p.risk_level not in HIGH_RISK:
        raise BadInput("This proposal is not high risk; no separate confirmation is needed.")
    if p.approval_status != "Approved" or p.approved_hash != p.content_hash:
        raise Conflict("Approve the current version first.")
    if typed.strip() != f"CONFIRM {p.change_code}":
        raise BadInput(f"Type exactly: CONFIRM {p.change_code}")
    p.high_risk_confirmed_by = actor
    p.high_risk_confirmed_at = utcnow()
    _event(db, p, actor, "high_risk_confirmed")
    db.commit()
    return p


def implementation_readiness(db: Session, p: ChangeProposal) -> dict:
    blockers = []
    if p.approval_status != "Approved":
        blockers.append("Not approved.")
    elif p.approved_hash != p.content_hash or p.approved_version != p.version:
        blockers.append("Proposal changed after approval — approve the current version.")
    if p.risk_level in HIGH_RISK and not (p.high_risk_confirmed_at and p.approved_at and
                                          p.high_risk_confirmed_at >= p.approved_at):
        blockers.append(f"High-risk change: separate confirmation required (type 'CONFIRM {p.change_code}').")
    if p.implementation_status in FINAL_IMPL:
        blockers.append("Already implemented.")
    if p.implementation_status == "In Progress":
        blockers.append("Implementation already in progress.")
    via_api = False
    api_note = ""
    if p.implementation_method == "shopify_api":
        from ..integrations.base import is_connected
        if not get_settings().cms_publish_enabled:
            api_note = "CMS publishing is disabled on the server (CMS_PUBLISH_ENABLED=false) — manual implementation."
        elif not is_connected(db, "shopify"):
            api_note = "Shopify Admin API not connected — manual implementation."
        else:
            via_api = True
    else:
        api_note = "This change type is applied manually (no safe API integration)."
    return {"ready": not blockers, "blockers": blockers, "via_api": via_api, "note": api_note}


def implement(db: Session, p: ChangeProposal, actor: str) -> dict:
    """Only a human (admin) calls this, after approval. Never called by the scheduler."""
    if actor in ("system", "scheduler", "ai"):
        raise Forbidden("Automated processes cannot implement website changes.")
    r = implementation_readiness(db, p)
    if not r["ready"]:
        raise Conflict("Cannot implement yet: " + " ".join(r["blockers"]), detail=r)
    if not r["via_api"]:
        p.implementation_status = "Manual Action Required"
        p.updated_at = utcnow()
        _event(db, p, actor, "implementation_package_ready", note=r["note"])
        db.commit()
        return {"mode": "manual", "package": implementation_package(p), "note": r["note"]}
    from ..integrations.shopify import Shopify, resource_from_url
    p.implementation_status = "In Progress"
    _event(db, p, actor, "implementation_started", method="shopify_api")
    db.commit()
    try:
        kind, handle = resource_from_url(p.url)
        with Shopify(db) as shop:
            res = shop.find(kind, handle)
            p.rollback_value = (res.get("seo_title") if p.change_type == "seo_title" else res.get("seo_description")) or ""
            shop.set_seo(res["id"], p.approved_value if p.change_type == "seo_title" else None,
                         p.approved_value if p.change_type == "meta_description" else None)
        p.implementation_status = "Implemented"
        p.implemented_at = utcnow()
        _event(db, p, actor, "implemented", method="shopify_api", resource=res["id"], previous_value=p.rollback_value)
        db.commit()
    except Exception as e:
        p.implementation_status = "Failed"
        _event(db, p, actor, "implementation_failed", error=str(e)[:500])
        db.commit()
        return {"mode": "api", "ok": False, "error": str(e)}
    v = verify(db, p, actor)
    return {"mode": "api", "ok": True, "verification": v}


def mark_applied(db: Session, p: ChangeProposal, actor: str, note: str = "") -> dict:
    if p.implementation_status not in ("Manual Action Required", "Failed"):
        raise Conflict("Only changes waiting for manual implementation can be marked as applied.")
    if p.approved_hash != p.content_hash:
        raise Conflict("Proposal changed after approval.")
    _event(db, p, actor, "marked_applied", note=note)
    if p.change_type == "disavow":
        p.implementation_status = "Implemented"
        p.implemented_at = utcnow()
        p.verification_detail = {"ok": None, "method": "Not verifiable automatically: the disavow file is uploaded by a "
                                                       "person in Google Search Console's Disavow tool."}
        db.commit()
        return {"verification": p.verification_detail}
    p.implemented_at = utcnow()
    db.commit()
    return {"verification": verify(db, p, actor, manual=True)}


# ------------------------------------------------------------------------------------------- verification
def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(s or "")).strip().lower()


def check_live(p: ChangeProposal) -> dict:
    from .live import fetch_live, page_facts
    value = p.approved_value or p.proposed_value
    if p.change_type == "redirect":
        r = fetch_live(p.url, follow=False, cache_bust=False)
        loc = r["headers"].get("location", "")
        target = value.strip().split()[-1]
        ok = r["status"] in (301, 308) and loc.rstrip("/").endswith(urlparse(target).path.rstrip("/") or "/")
        return {"ok": ok, "observed": f"HTTP {r['status']} → {loc or '(no redirect)'}"}
    if p.change_type == "robots":
        r = fetch_live(site_url().rstrip("/") + "/robots.txt", cache_bust=False)
        lines = [l.strip() for l in value.splitlines() if l.strip() and not l.strip().startswith("#")]
        missing = [l for l in lines if l.lower() not in r["text"].lower()]
        return {"ok": not missing, "observed": "all lines present" if not missing else f"missing: {missing[:3]}"}
    r = fetch_live(p.url)
    if r["status"] != 200:
        return {"ok": False, "observed": f"HTTP {r['status']}"}
    f = page_facts(r["html"])
    v = _clean(value)
    if p.change_type == "seo_title":
        return {"ok": v in _clean(f["title"]), "observed": f["title"]}
    if p.change_type == "meta_description":
        return {"ok": _clean(f["meta_description"]) == v, "observed": f["meta_description"]}
    if p.change_type == "h1":
        return {"ok": any(_clean(h) == v for h in f["h1"]), "observed": f["h1"][:3]}
    if p.change_type == "alt_text":
        sel = urlparse(p.target_selector).path.rsplit("/", 1)[-1].split("?")[0]
        imgs = [i for i in f["images"] if sel and sel in (i["src"] or "")]
        return {"ok": any(_clean(i["alt"] or "") == v for i in imgs), "observed": [i["alt"] for i in imgs][:3]}
    if p.change_type == "canonical":
        return {"ok": f["canonical"].rstrip("/") == value.strip().rstrip("/"), "observed": f["canonical"]}
    if p.change_type == "noindex":
        want_noindex = "noindex" in v and "remove" not in v
        has = "noindex" in f["meta_robots"] or "noindex" in r["headers"].get("x-robots-tag", "")
        return {"ok": has == want_noindex, "observed": f["meta_robots"] or "(no meta robots)"}
    if p.change_type == "schema":
        try:
            want = json.loads(value).get("@type")
        except Exception:
            want = None
        found = " ".join(f["json_ld"])
        return {"ok": bool(want) and f'"{want}"' in found.replace("'", '"'), "observed": f"{len(f['json_ld'])} JSON-LD blocks"}
    if p.change_type == "internal_link":
        target = (p.target_selector or value).strip()
        tpath = urlparse(target).path.rstrip("/")
        ok = any(urlparse(h).path.rstrip("/") == tpath for h in f["links"]) if tpath else False
        return {"ok": ok, "observed": f"{len(f['links'])} links on page"}
    # content / other: the first meaningful sentence of the proposal must appear on the page
    plain = _clean(re.sub(r"<[^>]+>", " ", value))
    snippet = plain[:80]
    return {"ok": bool(snippet) and snippet in _clean(f["text"]), "observed": f"{f['word_count']} words on page"}


def verify(db: Session, p: ChangeProposal, actor: str = "system", manual: bool = False) -> dict:
    try:
        res = check_live(p)
    except Exception as e:
        res = {"ok": False, "observed": f"could not fetch: {e}"}
    res["checked_at"] = utcnow().isoformat() + "Z"
    p.verification_detail = res
    if res["ok"]:
        p.implementation_status = "Verified"
        p.verified_at = utcnow()
        _event(db, p, actor, "verified", observed=str(res.get("observed"))[:500])
    else:
        if p.implementation_method == "shopify_api" and p.implementation_status == "Implemented":
            # storefront caches can lag; the daily job retries for 48 h before marking Failed
            if p.implemented_at and utcnow() - p.implemented_at > timedelta(hours=48):
                p.implementation_status = "Failed"
            _event(db, p, actor, "verification_failed", observed=str(res.get("observed"))[:500])
        else:
            p.implementation_status = "Failed"
            _event(db, p, actor, "verification_failed", observed=str(res.get("observed"))[:500],
                   note="Change not found on the live page.")
    p.updated_at = utcnow()
    db.commit()
    return res


def implementation_package(p: ChangeProposal) -> dict:
    from . import issue_catalog as cat
    how = ""
    code = p.source_ref.split(":")[0] if p.source_ref else ""
    if code in cat.CATALOG:
        how = cat.CATALOG[code]["implementation"]
    elif p.change_type in ("seo_title", "meta_description"):
        how = cat.SH_PRODUCT_SEO
    steps = {
        "seo_title": ["Open the page in Shopify admin (see 'Where').", "Search engine listing → Edit → Page title.",
                      "Paste the approved value exactly.", "Save, then click 'Verify on live site' here."],
        "meta_description": ["Open the page in Shopify admin.", "Search engine listing → Edit → Meta description.",
                             "Paste the approved value exactly.", "Save, then click 'Verify on live site' here."],
        "redirect": ["Shopify admin → Online Store → Navigation → URL Redirects → Create URL redirect.",
                     "Redirect from: the affected URL path. Redirect to: the approved target.", "Save and verify here."],
        "robots": ["Shopify admin → Online Store → Themes → Edit code → templates/robots.txt.liquid.",
                   "Add the approved lines exactly; do not remove Shopify's default rules.", "Save and verify here."],
        "disavow": ["Download the disavow file from Backlinks → Disavow.", "Open Google Search Console → Disavow links tool.",
                    "Upload the file for the oakcraft.in property.", "Mark as applied here (cannot be verified automatically)."],
    }.get(p.change_type, ["Apply the approved value at the location described in 'Where'.", "Save, then verify here."])
    return {"change_code": p.change_code, "version": p.approved_version, "url": p.url, "change_type": p.change_type,
            "target": p.target_selector, "existing_value": p.existing_value, "approved_value": p.approved_value,
            "where": how, "steps": steps, "risk": p.risk_level, "risk_note": p.potential_risk,
            "approved_by": p.approved_by, "approved_at": p.approved_at.isoformat() + "Z" if p.approved_at else None}


def package_markdown(p: ChangeProposal) -> str:
    k = implementation_package(p)
    lines = [f"# {k['change_code']} — implementation package (version {k['version']})", "",
             f"**URL:** {k['url']}", f"**Change type:** {k['change_type']}", f"**Risk:** {k['risk']} — {k['risk_note']}",
             f"**Approved by:** {k['approved_by']} at {k['approved_at']}", ""]
    if k["target"]:
        lines.append(f"**Target element:** {k['target']}\n")
    lines += ["## Existing value", "```", k["existing_value"] or "(empty)", "```", "## Approved value", "```",
              k["approved_value"], "```", "## Where", k["where"] or "-", "", "## Steps"]
    lines += [f"{i}. {s}" for i, s in enumerate(k["steps"], 1)]
    lines += ["", "Do not change anything other than the approved value. After applying, use 'Verify on live site' — "
                  "the platform only marks the change as done once it is visible on oakcraft.in."]
    return "\n".join(lines)


def to_dict(p: ChangeProposal, with_events: bool = False) -> dict:
    d = {c: getattr(p, c) for c in ("id", "change_code", "category", "change_type", "url", "target_selector",
                                    "existing_value", "proposed_value", "reason", "seo_benefit", "potential_risk",
                                    "risk_level", "priority", "source", "source_ref", "author", "version",
                                    "content_hash", "approval_status", "implementation_status",
                                    "implementation_method", "approved_version", "approved_by", "high_risk_confirmed_by",
                                    "verification_detail", "created_by")}
    for c in ("created_at", "updated_at", "approved_at", "implemented_at", "verified_at", "high_risk_confirmed_at"):
        v = getattr(p, c)
        d[c] = v.isoformat() + "Z" if v else None
    d["state"] = overall_state(p)
    d["high_risk"] = p.risk_level in HIGH_RISK
    d["approval_valid"] = p.approval_status == "Approved" and p.approved_hash == p.content_hash
    if with_events:
        d["events"] = [{"ts": e.ts.isoformat() + "Z", "actor": e.actor, "event": e.event, "version": e.version,
                        "proposed_value": e.proposed_value, "detail": e.detail} for e in p.events]
    return d
