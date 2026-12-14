"""Database schema. Works on SQLite (default) and PostgreSQL (set DATABASE_URL)."""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# --------------------------------------------------------------------------- users & security
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="viewer")  # admin|manager|analyst|viewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ApiToken(Base):
    """Long-lived service tokens (e.g. for the Google Apps Script mirror). Only a hash is stored."""
    __tablename__ = "api_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    prefix: Mapped[str] = mapped_column(String(16))
    role: Mapped[str] = mapped_column(String(20), default="viewer")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_used: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_email: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(80), index=True)
    target: Mapped[str] = mapped_column(String(500), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str] = mapped_column(String(64), default="")


class Credential(Base):
    """Encrypted provider credentials. Connection state lives in ServiceStatus."""
    __tablename__ = "credentials"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), unique=True)
    data_encrypted: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by: Mapped[str] = mapped_column(String(255), default="")


class ServiceStatus(Base):
    """Connection state per service (gsc, ga4, pagespeed, claude, dataforseo, gbp, shopify, smtp).
    A service is 'connected' only after its last real connection test passed."""
    __tablename__ = "service_status"
    service: Mapped[str] = mapped_column(String(30), primary_key=True)
    status: Mapped[str] = mapped_column(String(30), default="not_configured")  # not_configured|configured_untested|connected|failed
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")


class OAuthState(Base):
    """One-time OAuth state + PKCE verifier (valid 10 minutes)."""
    __tablename__ = "oauth_states"
    state: Mapped[str] = mapped_column(String(100), primary_key=True)
    service: Mapped[str] = mapped_column(String(30))
    code_verifier: Mapped[str] = mapped_column(String(200))
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DataSync(Base):
    """Last successful data pull per source, shown on every dashboard card."""
    __tablename__ = "data_sync"
    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")


class ApiUsage(Base):
    __tablename__ = "api_usage"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    provider: Mapped[str] = mapped_column(String(40), index=True)
    endpoint: Mapped[str] = mapped_column(String(300))
    status_code: Mapped[int] = mapped_column(Integer, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    units: Mapped[float] = mapped_column(Float, default=0.0)  # tokens / cost / quota units
    error: Mapped[str] = mapped_column(Text, default="")


class ErrorEvent(Base):
    __tablename__ = "error_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    source: Mapped[str] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text, default="")


# --------------------------------------------------------------------------- audit / crawl
class AuditRun(Base):
    __tablename__ = "audit_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_url: Mapped[str] = mapped_column(String(500))
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running|completed|failed
    trigger: Mapped[str] = mapped_column(String(20), default="manual")
    pages_crawled: Mapped[int] = mapped_column(Integer, default=0)
    health_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    technical_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overall_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    technical: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    pages = relationship("CrawledPage", back_populates="audit", cascade="all, delete-orphan")
    issues = relationship("Issue", back_populates="audit", cascade="all, delete-orphan")


class CrawledPage(Base):
    __tablename__ = "crawled_pages"
    id: Mapped[int] = mapped_column(primary_key=True)
    audit_id: Mapped[int] = mapped_column(ForeignKey("audit_runs.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(1000))
    final_url: Mapped[str] = mapped_column(String(1000), default="")
    status_code: Mapped[int] = mapped_column(Integer, default=0)
    depth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(Text, default="")
    meta_description: Mapped[str] = mapped_column(Text, default="")
    h1: Mapped[list] = mapped_column(JSON, default=list)
    canonical: Mapped[str] = mapped_column(String(1000), default="")
    indexable: Mapped[bool] = mapped_column(Boolean, default=True)
    in_sitemap: Mapped[bool] = mapped_column(Boolean, default=False)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    inlinks: Mapped[int] = mapped_column(Integer, default=0)
    response_ms: Mapped[int] = mapped_column(Integer, default=0)
    page_type: Mapped[str] = mapped_column(String(30), default="other")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    audit = relationship("AuditRun", back_populates="pages")


class Issue(Base):
    __tablename__ = "issues"
    id: Mapped[int] = mapped_column(primary_key=True)
    audit_id: Mapped[int] = mapped_column(ForeignKey("audit_runs.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(60), index=True)
    category: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(10))  # critical|high|medium|low
    priority: Mapped[str] = mapped_column(String(4))   # P1..P4
    url: Mapped[str] = mapped_column(String(1000), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    ai_explanation: Mapped[str] = mapped_column(Text, default="")
    proposal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    audit = relationship("AuditRun", back_populates="issues")


class PsiResult(Base):
    __tablename__ = "psi_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(1000))
    strategy: Mapped[str] = mapped_column(String(10))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    performance: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seo: Mapped[int | None] = mapped_column(Integer, nullable=True)
    accessibility: Mapped[int | None] = mapped_column(Integer, nullable=True)
    best_practices: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lab: Mapped[dict] = mapped_column(JSON, default=dict)
    field_data: Mapped[dict] = mapped_column(JSON, default=dict)
    failing_audits: Mapped[list] = mapped_column(JSON, default=list)


class UrlInspection(Base):
    __tablename__ = "url_inspections"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(1000), index=True)
    inspected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    verdict: Mapped[str] = mapped_column(String(30), default="")
    coverage_state: Mapped[str] = mapped_column(String(200), default="")
    indexing_state: Mapped[str] = mapped_column(String(60), default="")
    google_canonical: Mapped[str] = mapped_column(String(1000), default="")
    user_canonical: Mapped[str] = mapped_column(String(1000), default="")
    last_crawl_time: Mapped[str] = mapped_column(String(40), default="")
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


# --------------------------------------------------------------------------- analytics cache
class MetricDaily(Base):
    """Daily metrics pulled from Google (GSC / GA4). Verified first-party data only."""
    __tablename__ = "metric_daily"
    __table_args__ = (UniqueConstraint("source", "day", "dimension", "dim_value", name="uq_metric_daily"),
                      Index("ix_metric_daily_src_day", "source", "day"))
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20))       # gsc|ga4
    day: Mapped[date] = mapped_column(Date)
    dimension: Mapped[str] = mapped_column(String(30), default="total")  # total|device|country|channel
    dim_value: Mapped[str] = mapped_column(String(200), default="")
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ApiCache(Base):
    __tablename__ = "api_cache"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    payload: Mapped[dict | list] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# --------------------------------------------------------------------------- keywords & rankings
class Keyword(Base):
    __tablename__ = "keywords"
    id: Mapped[int] = mapped_column(primary_key=True)
    keyword: Mapped[str] = mapped_column(String(300), unique=True, index=True)
    topic: Mapped[str] = mapped_column(String(120), default="")
    category: Mapped[str] = mapped_column(String(40), default="")  # industry|buyer|long_tail|local|informational|transactional
    intent: Mapped[str] = mapped_column(String(30), default="")
    intent_source: Mapped[str] = mapped_column(String(40), default="")
    is_tracked: Mapped[bool] = mapped_column(Boolean, default=False)
    target_url: Mapped[str] = mapped_column(String(1000), default="")
    target_url_source: Mapped[str] = mapped_column(String(40), default="")
    search_volume: Mapped[int | None] = mapped_column(Integer, nullable=True)
    keyword_difficulty: Mapped[float | None] = mapped_column(Float, nullable=True)
    cpc: Mapped[float | None] = mapped_column(Float, nullable=True)
    competition: Mapped[str | None] = mapped_column(String(20), nullable=True)
    metrics_source: Mapped[str] = mapped_column(String(80), default="")
    metrics_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    gsc_position: Mapped[float | None] = mapped_column(Float, nullable=True)
    gsc_clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gsc_impressions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gsc_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    serp_position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    opportunity_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    opportunity_partial: Mapped[bool] = mapped_column(Boolean, default=True)
    recommended_action: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(40), default="manual")  # manual|ai_suggested|provider|gsc|competitor_gap
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Competitor(Base):
    __tablename__ = "competitors"
    id: Mapped[int] = mapped_column(primary_key=True)
    domain: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)        # provider estimates
    structure: Mapped[dict] = mapped_column(JSON, default=dict)      # from light crawl
    ai_analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RankSnapshot(Base):
    __tablename__ = "rank_snapshots"
    __table_args__ = (UniqueConstraint("keyword_id", "day", "device", "location", "domain", name="uq_rank_snapshot"),
                      Index("ix_rank_kw_day", "keyword_id", "day"))
    id: Mapped[int] = mapped_column(primary_key=True)
    keyword_id: Mapped[int] = mapped_column(ForeignKey("keywords.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)
    device: Mapped[str] = mapped_column(String(10), default="desktop")
    location: Mapped[str] = mapped_column(String(120), default="India")
    domain: Mapped[str] = mapped_column(String(255))  # own domain or competitor domain
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = not in top 100
    url: Mapped[str] = mapped_column(String(1000), default="")
    source: Mapped[str] = mapped_column(String(30), default="dataforseo")
    serp_features: Mapped[list] = mapped_column(JSON, default=list)


class GapKeyword(Base):
    __tablename__ = "gap_keywords"
    id: Mapped[int] = mapped_column(primary_key=True)
    competitor_id: Mapped[int] = mapped_column(ForeignKey("competitors.id", ondelete="CASCADE"), index=True)
    keyword: Mapped[str] = mapped_column(String(300))
    competitor_position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    competitor_url: Mapped[str] = mapped_column(String(1000), default="")
    search_volume: Mapped[int | None] = mapped_column(Integer, nullable=True)
    keyword_difficulty: Mapped[float | None] = mapped_column(Float, nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(10), default="medium")
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)


# --------------------------------------------------------------------------- backlinks
class BacklinkSnapshot(Base):
    __tablename__ = "backlink_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    target: Mapped[str] = mapped_column(String(255))
    taken_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    anchors: Mapped[list] = mapped_column(JSON, default=list)
    referring_domains: Mapped[list] = mapped_column(JSON, default=list)


class Backlink(Base):
    __tablename__ = "backlinks"
    __table_args__ = (UniqueConstraint("source_url", "target_url", name="uq_backlink"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source_url: Mapped[str] = mapped_column(String(1000))
    target_url: Mapped[str] = mapped_column(String(1000))
    domain_from: Mapped[str] = mapped_column(String(255), index=True)
    anchor: Mapped[str] = mapped_column(Text, default="")
    dofollow: Mapped[bool] = mapped_column(Boolean, default=True)
    domain_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spam_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_seen: Mapped[str] = mapped_column(String(40), default="")
    last_seen: Mapped[str] = mapped_column(String(40), default="")
    status: Mapped[str] = mapped_column(String(10), default="live")  # new|live|lost
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    flag_reasons: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DisavowCandidate(Base):
    """Never submitted automatically. A human must approve with evidence, then download the file."""
    __tablename__ = "disavow_candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    entry: Mapped[str] = mapped_column(String(1000), unique=True)  # domain:example.com or full URL
    reason: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="proposed")  # proposed|approved|rejected
    decided_by: Mapped[str] = mapped_column(String(255), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OutreachRecord(Base):
    __tablename__ = "outreach"
    id: Mapped[int] = mapped_column(primary_key=True)
    target_domain: Mapped[str] = mapped_column(String(255))
    contact: Mapped[str] = mapped_column(String(255), default="")
    opportunity_type: Mapped[str] = mapped_column(String(60), default="")
    status: Mapped[str] = mapped_column(String(20), default="planned")  # planned|contacted|replied|won|lost
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# --------------------------------------------------------------------------- content / on-page
class ContentPiece(Base):
    __tablename__ = "content_pieces"
    id: Mapped[int] = mapped_column(primary_key=True)
    content_type: Mapped[str] = mapped_column(String(40))
    topic: Mapped[str] = mapped_column(String(300))
    primary_keyword: Mapped[str] = mapped_column(String(300), default="")
    output: Mapped[dict] = mapped_column(JSON, default=dict)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    source_url: Mapped[str] = mapped_column(String(1000), default="")  # for "improve existing content"
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft|approval_requested|approved|rejected|archived
    proposal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ContentVersion(Base):
    __tablename__ = "content_versions"
    __table_args__ = (UniqueConstraint("content_id", "version", name="uq_content_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    content_id: Mapped[int] = mapped_column(ForeignKey("content_pieces.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(20), default="generate")  # generate|rewrite|improve|edit
    instructions: Mapped[str] = mapped_column(Text, default="")
    output: Mapped[dict] = mapped_column(JSON, default=dict)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OnPageAnalysis(Base):
    __tablename__ = "onpage_analyses"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(255), default="")
    before: Mapped[dict] = mapped_column(JSON, default=dict)
    findings: Mapped[list] = mapped_column(JSON, default=list)
    after: Mapped[dict] = mapped_column(JSON, default=dict)
    gsc_queries: Mapped[list] = mapped_column(JSON, default=list)
    score_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    proposal_ids: Mapped[list] = mapped_column(JSON, default=list)


# --------------------------------------------------------------------------- local SEO
class LocalListing(Base):
    __tablename__ = "local_listings"
    id: Mapped[int] = mapped_column(primary_key=True)
    directory: Mapped[str] = mapped_column(String(120))
    url: Mapped[str] = mapped_column(String(1000))
    last_checked: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fetch_status: Mapped[str] = mapped_column(String(60), default="not_checked")
    found: Mapped[dict] = mapped_column(JSON, default=dict)
    consistent: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    mismatches: Mapped[list] = mapped_column(JSON, default=list)


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    review_id: Mapped[str] = mapped_column(String(200), unique=True)
    source: Mapped[str] = mapped_column(String(30), default="google_business_profile")
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="")
    author: Mapped[str] = mapped_column(String(200), default="")
    created: Mapped[str] = mapped_column(String(40), default="")
    has_reply: Mapped[bool] = mapped_column(Boolean, default=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# --------------------------------------------------------------------------- action centre
class ActionItem(Base):
    __tablename__ = "action_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_code: Mapped[str] = mapped_column(String(20), unique=True)
    dedupe_key: Mapped[str] = mapped_column(String(300), unique=True)
    category: Mapped[str] = mapped_column(String(40))
    problem: Mapped[str] = mapped_column(Text)
    recommended_action: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(4), default="P3")
    priority_score: Mapped[float] = mapped_column(Float, default=0)
    status: Mapped[str] = mapped_column(String(20), default="Pending")  # Pending|In Progress|Completed|Rejected
    assigned_to: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    before_status: Mapped[str] = mapped_column(Text, default="")
    after_status: Mapped[str] = mapped_column(Text, default="")
    expected_benefit: Mapped[str] = mapped_column(Text, default="")
    actual_result: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(30), default="audit")  # audit|gsc|rankings|backlinks|local|ai|manual
    source_ref: Mapped[str] = mapped_column(String(200), default="")
    urls: Mapped[list] = mapped_column(JSON, default=list)
    evidence_basis: Mapped[str] = mapped_column(String(20), default="verified")  # verified|estimate|ai
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# --------------------------------------------------------------------------- approval workflow
class ChangeProposal(Base):
    """One proposed change to the live website. Approval is bound to (version, content_hash):
    any edit creates a new version and voids the earlier approval."""
    __tablename__ = "change_proposals"
    id: Mapped[int] = mapped_column(primary_key=True)
    change_code: Mapped[str] = mapped_column(String(20), unique=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(300), unique=True, nullable=True)
    category: Mapped[str] = mapped_column(String(40))          # on_page|technical|content|images|schema|links|backlinks|local
    change_type: Mapped[str] = mapped_column(String(40))       # seo_title|meta_description|h1|content|alt_text|schema|internal_link|canonical|redirect|robots|sitemap|noindex|url_change|disavow|other
    url: Mapped[str] = mapped_column(String(1000), default="")
    target_selector: Mapped[str] = mapped_column(String(1000), default="")  # e.g. image src for alt text
    existing_value: Mapped[str] = mapped_column(Text, default="")
    proposed_value: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    seo_benefit: Mapped[str] = mapped_column(Text, default="")
    potential_risk: Mapped[str] = mapped_column(Text, default="")
    risk_level: Mapped[str] = mapped_column(String(10), default="low")  # low|medium|high|critical
    priority: Mapped[str] = mapped_column(String(10), default="Medium")  # Critical|High|Medium|Low
    source: Mapped[str] = mapped_column(String(30), default="audit")
    source_ref: Mapped[str] = mapped_column(String(200), default="")
    author: Mapped[str] = mapped_column(String(20), default="ai")  # ai|rule|user
    version: Mapped[int] = mapped_column(Integer, default=1)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    approval_status: Mapped[str] = mapped_column(String(30), default="Pending")  # Pending|Approved|Rejected|Saved for Later|Revision Requested
    implementation_status: Mapped[str] = mapped_column(String(30), default="Not Started")  # Not Started|In Progress|Manual Action Required|Implemented|Failed|Verified
    implementation_method: Mapped[str] = mapped_column(String(20), default="manual")  # shopify_api|manual
    approved_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_hash: Mapped[str] = mapped_column(String(64), default="")
    approved_value: Mapped[str] = mapped_column(Text, default="")
    approved_by: Mapped[str] = mapped_column(String(255), default="")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    high_risk_confirmed_by: Mapped[str] = mapped_column(String(255), default="")
    high_risk_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    implemented_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verification_detail: Mapped[dict] = mapped_column(JSON, default=dict)
    rollback_value: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(255), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    events = relationship("ChangeEvent", back_populates="proposal", cascade="all, delete-orphan",
                          order_by="ChangeEvent.id")


class ChangeEvent(Base):
    __tablename__ = "change_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("change_proposals.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    actor: Mapped[str] = mapped_column(String(255), default="system")
    event: Mapped[str] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer, default=1)
    proposed_value: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    proposal = relationship("ChangeProposal", back_populates="events")


# --------------------------------------------------------------------------- reports & automation
class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("kind", "period_start", "period_end", "revision", name="uq_report_period"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # daily|weekly|monthly|custom|audit
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    generated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    generated_by: Mapped[str] = mapped_column(String(255), default="scheduler")
    status: Mapped[str] = mapped_column(String(20), default="completed")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    pdf_path: Mapped[str] = mapped_column(String(500), default="")
    xlsx_path: Mapped[str] = mapped_column(String(500), default="")
    csv_path: Mapped[str] = mapped_column(String(500), default="")
    pages: Mapped[int | None] = mapped_column(Integer, nullable=True)


class JobRun(Base):
    __tablename__ = "job_runs"
    __table_args__ = (UniqueConstraint("job_name", "period_key", name="uq_job_period"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_name: Mapped[str] = mapped_column(String(40), index=True)
    period_key: Mapped[str] = mapped_column(String(60))
    trigger: Mapped[str] = mapped_column(String(20), default="scheduled")
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|success|partial|failed|skipped
    requested_by: Mapped[str] = mapped_column(String(255), default="scheduler")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    queued_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    tasks: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, default="")
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class JobLog(Base):
    __tablename__ = "job_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("job_runs.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    level: Mapped[str] = mapped_column(String(10), default="INFO")
    message: Mapped[str] = mapped_column(Text)


# --------------------------------------------------------------------------- assistant
class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    messages = relationship("ChatMessage", back_populates="session", cascade="all, delete-orphan",
                            order_by="ChatMessage.id")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(10))  # user|assistant
    content: Mapped[str] = mapped_column(Text)
    context_sources: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    session = relationship("ChatSession", back_populates="messages")
