"""Prepares change proposals for audit issues (AI-written or rule-based) and AI explanations.
Proposals are drafts — see approvals.py for the approval rules."""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from ..errors import BadInput, NotConnected
from ..integrations.base import is_connected
from ..models import ChangeProposal, CrawledPage, Issue
from ..settings_store import get_setting, site_url
from . import approvals
from . import issue_catalog as cat
from .prompts import system_base

PRIORITY_FROM_SEV = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}
AI_TYPES = {"seo_title", "meta_description", "h1", "alt_text", "content"}


def _page(db: Session, issue: Issue) -> CrawledPage | None:
    return db.query(CrawledPage).filter_by(audit_id=issue.audit_id, url=issue.url).first()


def _claude(db: Session):
    from ..integrations.claude import Claude
    return Claude(db)


def _gsc_queries_for(db: Session, url: str) -> list[dict]:
    from .analytics import page_queries
    try:
        return page_queries(db, url, limit=15)
    except Exception:
        return []


def _ai_value(db: Session, issue: Issue, page: CrawledPage | None, change_type: str, extra: str = "") -> dict:
    ctx = {
        "url": issue.url, "issue": issue.name, "issue_detail": issue.detail,
        "current_title": page.title if page else "", "current_meta_description": page.meta_description if page else "",
        "h1": page.h1 if page else [], "h2": (page.data or {}).get("h2", [])[:10] if page else [],
        "page_type": page.page_type if page else "", "text_sample": (page.data or {}).get("text_sample", "") if page else "",
        "search_console_queries_for_this_page": _gsc_queries_for(db, issue.url),
    }
    spec = {
        "seo_title": "a new SEO title of 50–60 characters (main keyword first, ends with '| Oakcraft')",
        "meta_description": "a new meta description of 120–155 characters with the main keyword, one concrete benefit "
                            "from the page text and a call to action",
        "h1": "a single clear H1 of under 70 characters that states the page topic",
        "alt_text": "ALT text of 5–12 words describing the image (you cannot see it — infer only from the file name and "
                    "page context, and keep it generic if unsure)",
        "content": "an additional content section in simple HTML (<h2>, <p>, <ul>) of 200–350 words that makes the page "
                   "more useful and unique, using only facts present in the page context; mark missing facts [NEEDS FACT]",
    }[change_type]
    prompt = (f"Prepare {spec} for this Oakcraft page.\n{extra}\nPage context (JSON):\n{json.dumps(ctx, ensure_ascii=False)[:9000]}\n\n"
              "Return JSON: {\"proposed_value\": string, \"reason\": string (why this fixes the issue, 1–2 sentences), "
              "\"seo_benefit\": string (expected benefit, 1 sentence, no invented numbers)}")
    with _claude(db) as c:
        out = c.complete_json(system_base(db), prompt, max_tokens=1500 if change_type != "content" else 3000)
    if not out.get("proposed_value"):
        raise BadInput("AI returned an empty proposal.")
    return out


def _closest_url(db: Session, audit_id: int, url: str) -> str:
    rows = db.query(CrawledPage.url).filter(CrawledPage.audit_id == audit_id, CrawledPage.status_code == 200).all()
    path = urlparse(url).path.lower()
    best, score = site_url(db), 0.0
    for (u,) in rows:
        s = SequenceMatcher(None, path, urlparse(u).path.lower()).ratio()
        if s > score and u.rstrip("/") != url.rstrip("/"):
            best, score = u, s
    return best


def prepare_for_issue(db: Session, issue: Issue, actor: str = "system", *, use_ai: bool = True,
                      image_index: int = 0) -> ChangeProposal:
    c = cat.get(issue.code)
    page = _page(db, issue)
    ct = c["change_type"]
    pr = PRIORITY_FROM_SEV[c["severity"]]
    reason = f"{issue.name}: {c['description']} {c['impact']}"
    benefit = c["impact"].replace("Google", "Google").strip()
    common = dict(category=c["category"], url=issue.url, priority=pr, source="audit",
                  source_ref=f"{issue.code}:{issue.id}", created_by=actor)
    if ct is None:
        # Not a page-level value change: produce a manual-instruction proposal.
        return approvals.create_proposal(db, change_type="other", existing_value=json.dumps(issue.detail)[:2000],
                                         proposed_value=f"{c['solution']}\n\nWhere: {c['implementation']}",
                                         reason=reason, seo_benefit=f"Resolves: {c['impact']}", author="rule",
                                         risk_level=c["risk"], dedupe_key=f"issue:{issue.code}:{issue.url}", **common)
    if ct in AI_TYPES and use_ai and is_connected(db, "claude"):
        existing = {"seo_title": page.title if page else "", "meta_description": page.meta_description if page else "",
                    "h1": " | ".join(page.h1) if page else "", "content": (page.data or {}).get("text_sample", "") if page else ""}
        selector = ""
        extra = ""
        if ct == "alt_text":
            imgs = issue.detail.get("images") or []
            if not imgs:
                raise BadInput("No image listed for this issue.")
            selector = imgs[min(image_index, len(imgs) - 1)]
            existing["alt_text"] = ""
            extra = f"Image file: {selector}"
        out = _ai_value(db, issue, page, ct, extra)
        return approvals.create_proposal(db, change_type=ct, existing_value=existing.get(ct, ""),
                                         proposed_value=out["proposed_value"], reason=out.get("reason") or reason,
                                         seo_benefit=out.get("seo_benefit") or benefit, author="ai",
                                         target_selector=selector, risk_level=c["risk"],
                                         dedupe_key=f"issue:{issue.code}:{issue.url}:{selector}", **common)
    # ---- rule-based proposals (no AI needed)
    d = issue.detail or {}
    if issue.code in ("BROKEN_INTERNAL_LINK", "LINK_TO_REDIRECT", "BROKEN_EXTERNAL_LINK") and d.get("links"):
        link = d["links"][0]
        target = link.get("final") or (_closest_url(db, issue.audit_id, link["url"]) if issue.code == "BROKEN_INTERNAL_LINK" else "")
        proposed = (f"Change the link to {link['url']} so it points to {target}" if target else
                    f"Remove or replace the link to {link['url']}")
        return approvals.create_proposal(db, change_type="internal_link", existing_value=link["url"],
                                         proposed_value=proposed, target_selector=target, reason=reason,
                                         seo_benefit=c["impact"], author="rule", risk_level=c["risk"],
                                         dedupe_key=f"issue:{issue.code}:{issue.url}:{link['url']}", **common)
    if issue.code == "PAGE_404":
        target = _closest_url(db, issue.audit_id, issue.url)
        return approvals.create_proposal(db, change_type="redirect", existing_value=f"{issue.url} returns HTTP {d.get('status')}",
                                         proposed_value=f"301 redirect {urlparse(issue.url).path} → {target}",
                                         reason=reason + (f" Linked from {len(d.get('linked_from', []))} page(s)." if d.get("linked_from") else ""),
                                         seo_benefit="Recovers visitors and link value going to the dead URL.",
                                         author="rule", dedupe_key=f"issue:{issue.code}:{issue.url}", **common)
    if issue.code in ("REDIRECT_CHAIN", "REDIRECT_302") and d.get("chain"):
        final = d["chain"][-1][0]
        return approvals.create_proposal(db, change_type="redirect", existing_value=" → ".join(f"{u} ({s})" for u, s in d["chain"]),
                                         proposed_value=f"301 redirect {urlparse(issue.url).path} → {final}",
                                         reason=reason, seo_benefit="One hop instead of several; faster and keeps link value.",
                                         author="rule", dedupe_key=f"issue:{issue.code}:{issue.url}", **common)
    if issue.code in ("CANONICAL_MISSING", "CANONICAL_MULTIPLE", "CANONICAL_BROKEN", "CANONICAL_HTTP"):
        return approvals.create_proposal(db, change_type="canonical", existing_value=", ".join(d.get("canonicals") or [d.get("canonical", "")]),
                                         proposed_value=issue.url.replace("http://", "https://") if issue.url.startswith("http://oakcraft") else issue.url,
                                         reason=reason, seo_benefit=c["impact"], author="rule",
                                         dedupe_key=f"issue:{issue.code}:{issue.url}", **common)
    if issue.code in ("NOINDEX", "NOINDEX_IN_SITEMAP"):
        return approvals.create_proposal(db, change_type="noindex", existing_value=d.get("meta_robots") or d.get("x_robots_tag") or "noindex",
                                         proposed_value="Remove noindex (make the page indexable: index, follow)",
                                         reason=reason + " Only approve if this page should appear in Google.",
                                         seo_benefit="The page becomes eligible to rank.", author="rule",
                                         dedupe_key=f"issue:{issue.code}:{issue.url}", **common)
    if issue.code == "ROBOTS_NO_SITEMAP":
        return approvals.create_proposal(db, change_type="robots", existing_value="(no Sitemap line)",
                                         proposed_value=f"Sitemap: {site_url(db)}sitemap.xml", reason=reason,
                                         seo_benefit=c["impact"], author="rule", dedupe_key=f"issue:{issue.code}", **common)
    if issue.code == "SCHEMA_ORG_MISSING":
        nap = get_setting(db, "nap") or {}
        org = {"@context": "https://schema.org", "@type": "Organization", "name": nap.get("business_name") or "Oakcraft",
               "url": site_url(db), "email": (nap.get("emails") or [None])[0],
               "contactPoint": [{"@type": "ContactPoint", "telephone": ph, "contactType": "customer service",
                                 "areaServed": "IN"} for ph in (nap.get("phones") or [])[:2]],
               "sameAs": ["[NEEDS FACT: social profile URLs]"]}
        return approvals.create_proposal(db, change_type="schema", existing_value="(no Organization schema)",
                                         proposed_value=json.dumps(org, indent=2, ensure_ascii=False), reason=reason,
                                         seo_benefit="Clearer brand entity for Google and AI answers.", author="rule",
                                         dedupe_key=f"issue:{issue.code}", **common)
    if ct in AI_TYPES:
        if issue.code in ("TITLE_MISSING", "TITLE_TOO_SHORT", "TITLE_TOO_LONG", "TITLE_DUPLICATE") and page and page.h1:
            proposed = f"{page.h1[0][:46]} | Oakcraft"
            return approvals.create_proposal(db, change_type="seo_title", existing_value=page.title or "",
                                             proposed_value=proposed, reason=reason + " (Rule-based draft from the H1; "
                                             "connect Claude for a keyword-optimised version.)",
                                             seo_benefit=benefit, author="rule",
                                             dedupe_key=f"issue:{issue.code}:{issue.url}:", **common)
        raise NotConnected("claude", "Claude API is needed to write this proposal. Connect it in Settings → Connections.")
    return approvals.create_proposal(db, change_type=ct, existing_value=json.dumps(d)[:2000],
                                     proposed_value=f"{c['solution']}\n\nWhere: {c['implementation']}", reason=reason,
                                     seo_benefit=c["impact"], author="rule", risk_level=c["risk"],
                                     dedupe_key=f"issue:{issue.code}:{issue.url}", **common)


def ai_revise(db: Session, p: ChangeProposal, instructions: str) -> str:
    prompt = (f"Revise this proposed website change following the reviewer's instructions.\n"
              f"Change type: {p.change_type}\nURL: {p.url}\nExisting value: {p.existing_value[:3000]}\n"
              f"Current proposal: {p.proposed_value[:6000]}\nReason: {p.reason}\n"
              f"Reviewer instructions: {instructions}\n\nReturn JSON: {{\"proposed_value\": string}}")
    with _claude(db) as c:
        out = c.complete_json(system_base(db), prompt, max_tokens=3000)
    v = (out.get("proposed_value") or "").strip()
    if not v:
        raise BadInput("AI returned an empty revision.")
    return v


def explain_issue(db: Session, issue: Issue) -> str:
    if issue.ai_explanation:
        return issue.ai_explanation
    if not is_connected(db, "claude"):
        raise NotConnected("claude")
    c = cat.get(issue.code)
    page = _page(db, issue)
    prompt = (f"Explain this SEO issue on oakcraft.in to the business owner in 3–5 short sentences: what is wrong on "
              f"this specific page, why it matters for Oakcraft's sales, and the exact fix in Shopify.\n"
              f"Issue: {c['name']} (severity {c['severity']}). URL: {issue.url}\nDetail: {json.dumps(issue.detail)[:2000]}\n"
              f"Page title: {page.title if page else ''}; H1: {page.h1 if page else ''}\n"
              f"Reference fix: {c['solution']} {c['implementation']}\nPlain text only.")
    from ..integrations.claude import Claude
    with Claude(db) as cl:
        text = cl.complete(system_base(db), [{"role": "user", "content": prompt}], max_tokens=500)
    issue.ai_explanation = text.strip()
    db.commit()
    return issue.ai_explanation


def auto_prepare(db: Session, audit_id: int, limit: int, log=print) -> int:
    """Daily job: draft proposals for the highest-priority issues that have none yet (approval still required)."""
    if limit <= 0:
        return 0
    order = {"P1": 0, "P2": 1, "P3": 2, "P4": 3}
    candidates = [i for i in db.query(Issue).filter(Issue.audit_id == audit_id, Issue.proposal_id.is_(None)).all()
                  if cat.get(i.code)["change_type"] in ("seo_title", "meta_description", "h1", "schema", "internal_link", "alt_text")]
    candidates.sort(key=lambda i: (order.get(i.priority, 9), i.code))
    made, warned = 0, False
    for issue in candidates:
        if made >= limit:
            break
        try:
            p = prepare_for_issue(db, issue, "ai")
            issue.proposal_id = p.id
            db.commit()
            made += 1
        except NotConnected:
            if not warned:
                log("Claude not connected — AI-written proposals skipped (rule-based ones still prepared).")
                warned = True
        except Exception as e:
            log(f"Could not prepare proposal for {issue.code} {issue.url}: {e}")
    return made
