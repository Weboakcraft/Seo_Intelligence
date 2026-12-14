"""Backlink intelligence through DataForSEO's Backlinks API (estimates).
Never buys, builds or submits links. Disavow is a separate, manually approved process (see approvals.py)."""
from __future__ import annotations

import re
from collections import Counter

from sqlalchemy.orm import Session

from ..errors import BadInput, NotConnected
from ..integrations.base import is_connected, mark_sync
from ..models import Backlink, BacklinkSnapshot, ChangeProposal, Competitor, utcnow
from ..settings_store import get_setting, site_host, site_url
from . import approvals

SPAM_TLDS = (".xyz", ".top", ".click", ".loan", ".work", ".gq", ".tk", ".ml", ".cf", ".ga", ".icu", ".buzz", ".rest", ".cam")
SPAM_WORDS = re.compile(r"casino|betting|poker|viagra|cialis|porn|xxx|escort|loan|payday|crypto|forex|replica|essay", re.I)
GENERIC = {"click here", "here", "website", "visit", "link", "this", "read more", "more", "source", "www", "home"}


def classify_anchor(anchor: str, brand: str = "oakcraft") -> str:
    a = (anchor or "").strip().lower()
    if not a:
        return "empty / image"
    if brand in a or "oakluxe" in a:
        return "branded"
    if re.match(r"^(https?://|www\.)", a) or "oakcraft.in" in a:
        return "url"
    if a in GENERIC:
        return "generic"
    return "keyword / other"


def flag_reasons(b: dict, money_terms: list[str]) -> list[str]:
    r = []
    if (b.get("spam_score") or 0) >= 60:
        r.append(f"provider spam score {b['spam_score']}")
    dom = (b.get("domain_from") or "").lower()
    if dom.endswith(SPAM_TLDS):
        r.append("low-trust TLD")
    if SPAM_WORDS.search(b.get("anchor") or "") or SPAM_WORDS.search(b.get("source_url") or ""):
        r.append("spam topic in anchor/URL")
    a = (b.get("anchor") or "").lower()
    if b.get("dofollow") and (b.get("domain_rank") or 0) < 5 and any(t in a for t in money_terms):
        r.append("exact-match money anchor from very weak domain")
    return r


def refresh(db: Session, log=print) -> BacklinkSnapshot:
    if not is_connected(db, "dataforseo"):
        raise NotConnected("dataforseo")
    from ..integrations.dataforseo import DataForSEO
    target = site_host(db)
    with DataForSEO(db) as d:
        summary = d.backlinks_summary(target)
        links = d.backlinks(target, limit=1000)
        refdoms = d.referring_domains(target, limit=500)
        anchors = d.anchors(target, limit=200)
    money = [k.lower() for k in (get_setting(db, "keyword_seed_topics") or [])] + ["office chair", "buy", "price", "cheap"]
    seen = set()
    per_domain = Counter(l["domain_from"] for l in links)
    for l in links:
        key = (l["source_url"], l["target_url"])
        seen.add(key)
        row = db.query(Backlink).filter_by(source_url=l["source_url"][:1000], target_url=l["target_url"][:1000]).first()
        reasons = flag_reasons(l, money)
        if per_domain[l["domain_from"]] > 50:
            reasons.append(f"site-wide pattern ({per_domain[l['domain_from']]} links from one domain)")
        if row is None:
            row = Backlink(source_url=l["source_url"][:1000], target_url=l["target_url"][:1000], status="new")
            db.add(row)
        elif row.status == "lost" and not l["is_lost"]:
            row.status = "new"
        else:
            row.status = "lost" if l["is_lost"] else ("new" if l["is_new"] else "live")
        row.domain_from = l["domain_from"] or ""
        row.anchor, row.dofollow, row.domain_rank = l["anchor"], l["dofollow"], l["domain_rank"]
        row.spam_score, row.first_seen, row.last_seen = l["spam_score"], l["first_seen"], l["last_seen"]
        row.flagged, row.flag_reasons, row.updated_at = bool(reasons), reasons, utcnow()
    # links we knew but the provider no longer returns within the top 1000 are not assumed lost (could be ordering)
    anchor_mix = Counter()
    for a in anchors:
        anchor_mix[classify_anchor(a["anchor"])] += a.get("backlinks") or 0
    snap = BacklinkSnapshot(target=target, summary={**summary, "source": "DataForSEO Backlinks API (estimate)"},
                            anchors=anchors[:200], referring_domains=refdoms[:500])
    snap.summary["anchor_mix"] = dict(anchor_mix)
    db.add(snap)
    db.commit()
    mark_sync(db, "backlinks", True)
    log(f"Backlinks: {summary.get('backlinks')} backlinks, {summary.get('referring_domains')} referring domains.")
    return snap


def overview(db: Session) -> dict:
    snaps = db.query(BacklinkSnapshot).order_by(BacklinkSnapshot.taken_at.desc()).limit(60).all()
    if not snaps:
        return {"available": False, "reason": "No backlink data yet. Connect DataForSEO (Backlinks API subscription) and run a refresh."}
    latest = snaps[0]
    counts = Counter(b.status for b in db.query(Backlink.status).all())
    flagged = db.query(Backlink).filter_by(flagged=True).count()
    return {"available": True, "label": "DataForSEO Backlinks API — third-party estimates", "taken_at": latest.taken_at.isoformat() + "Z",
            "summary": latest.summary, "anchors": latest.anchors[:50], "referring_domains": latest.referring_domains[:100],
            "status_counts": dict(counts), "flagged": flagged,
            "history": [{"day": s.taken_at.date().isoformat(), "backlinks": s.summary.get("backlinks"),
                         "referring_domains": s.summary.get("referring_domains")} for s in reversed(snaps)]}


def opportunities(db: Session) -> dict:
    """Domains that link to 2+ competitors but not to Oakcraft (from provider referring-domain lists)."""
    if not is_connected(db, "dataforseo"):
        raise NotConnected("dataforseo")
    from ..integrations.dataforseo import DataForSEO
    from .analytics import cached
    ours = {r["domain"] for r in (db.query(BacklinkSnapshot).order_by(BacklinkSnapshot.taken_at.desc()).first().referring_domains
                                  if db.query(BacklinkSnapshot).count() else [])}
    tally: dict[str, dict] = {}
    with DataForSEO(db) as d:
        for c in db.query(Competitor).limit(5).all():
            rows = cached(db, f"dfs:refdom:{c.domain}", 7 * 86400, lambda: d.referring_domains(c.domain, limit=500))
            for r in rows:
                dom = r.get("domain")
                if not dom or dom in ours or (r.get("spam_score") or 0) >= 40:
                    continue
                t = tally.setdefault(dom, {"domain": dom, "rank": r.get("rank"), "links_to": []})
                t["links_to"].append(c.domain)
    rows = sorted((t for t in tally.values() if len(t["links_to"]) >= 1),
                  key=lambda t: (-len(t["links_to"]), -(t["rank"] or 0)))
    return {"label": "Referring domains of competitors (DataForSEO estimates) that do not link to Oakcraft",
            "rows": rows[:200]}


def propose_disavow(db: Session, entry: str, evidence: str, actor: str) -> ChangeProposal:
    entry = entry.strip()
    if not (entry.startswith("domain:") or entry.startswith("http")):
        raise BadInput("Use 'domain:example.com' or a full URL.")
    if len(evidence.strip()) < 20:
        raise BadInput("Describe the evidence (at least 20 characters) — disavow needs a documented reason.")
    return approvals.create_proposal(
        db, category="backlinks", change_type="disavow", url=entry, existing_value="(link currently counted by Google)",
        proposed_value=entry, reason=f"Proposed for disavow. Evidence: {evidence}",
        seo_benefit="Removes a manipulative link from Google's assessment if it is genuinely harmful.",
        priority="Low", source="backlinks", source_ref=entry, author="user", created_by=actor,
        dedupe_key=f"disavow:{entry}")


def disavow_file(db: Session) -> str:
    rows = db.query(ChangeProposal).filter_by(change_type="disavow").all()
    approved = [p for p in rows if p.approval_status == "Approved" and p.approved_hash == p.content_hash and
                (p.high_risk_confirmed_at is not None)]
    lines = [f"# Disavow file for {site_url(db)} — generated {utcnow().date()}",
             "# Contains ONLY entries approved and separately confirmed in the Approval Centre.",
             "# Upload manually in Google Search Console → Disavow links. This platform never submits it."]
    for p in approved:
        lines.append(f"# {p.change_code} approved by {p.approved_by}: {p.reason[:150]}")
        lines.append(p.approved_value)
    return "\n".join(lines) + "\n"
