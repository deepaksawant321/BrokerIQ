"""Unified BrokerIQ schema. One Customer / Advisor record shared by all three modules."""
from datetime import datetime, date

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric,
    String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from .crypto import EncryptedJSON, EncryptedText, blind_index
from .db import Base


def _now() -> datetime:
    return datetime.utcnow()


# ---------------------------------------------------------------- identity / access
class Role(Base):
    __tablename__ = "Roles"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    description: Mapped[str] = mapped_column(String(255), default="")


class User(Base):
    __tablename__ = "Users"
    id: Mapped[int] = mapped_column(primary_key=True)
    # Staff identity is encrypted like customer PII. Login needs lookup by email, which random-IV ciphertext cannot do,
    # so a keyed blind index (HMAC) of the normalised email is stored alongside and is what uniqueness/lookup use.
    email: Mapped[str] = mapped_column(EncryptedText("user.email"))
    email_bidx: Mapped[str] = mapped_column(String(64), unique=True)
    full_name: Mapped[str] = mapped_column(EncryptedText("user.full_name"))
    password_hash: Mapped[str] = mapped_column(String(255))
    role_id: Mapped[int] = mapped_column(ForeignKey("Roles.id"))
    advisor_id: Mapped[int | None] = mapped_column(ForeignKey("Advisors.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    role: Mapped[Role] = relationship()

    @validates("email")
    def _index_email(self, _key, value):
        self.email_bidx = blind_index(value)  # always in step with the email, however the row is created
        return value

    @classmethod
    def by_email(cls, db, email: str):
        """The ONLY correct way to find a user by email (the email column itself is encrypted)."""
        return db.query(cls).filter(cls.email_bidx == blind_index(email)).first()


class Advisor(Base):
    __tablename__ = "Advisors"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    full_name: Mapped[str] = mapped_column(String(150))
    branch: Mapped[str] = mapped_column(String(80))
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("Advisors.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class RelationshipManager(Base):
    """Portfolio assignment: which advisor is the RM of which customer (history kept)."""
    __tablename__ = "RelationshipManagers"
    id: Mapped[int] = mapped_column(primary_key=True)
    advisor_id: Mapped[int] = mapped_column(ForeignKey("Advisors.id"))
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"))
    assigned_on: Mapped[date] = mapped_column(Date, default=date.today)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (Index("ix_rm_customer_current", "customer_id", "is_current"),)


# ---------------------------------------------------------------- customers
class Customer(Base):
    __tablename__ = "Customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_code: Mapped[str] = mapped_column(String(20), unique=True)
    full_name: Mapped[str] = mapped_column(EncryptedText("customer.full_name"))  # PII: encrypted at rest, masked by role
    email: Mapped[str] = mapped_column(EncryptedText("customer.email"))
    phone: Mapped[str] = mapped_column(EncryptedText("customer.phone"))
    city: Mapped[str] = mapped_column(String(80))
    age_band: Mapped[str] = mapped_column(String(10))
    onboarded_on: Mapped[date] = mapped_column(Date)
    risk_profile: Mapped[str] = mapped_column(String(20), default="moderate")
    # consent & communication preferences (hard gate before any outreach)
    consent_marketing: Mapped[bool] = mapped_column(Boolean, default=True)
    consent_call_recording: Mapped[bool] = mapped_column(Boolean, default=True)
    pref_channel: Mapped[str] = mapped_column(String(20), default="call")
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|dormant|at_risk|closed
    __table_args__ = (Index("ix_customer_status", "status"),)


class CustomerAccount(Base):
    __tablename__ = "CustomerAccounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"), index=True)
    account_no: Mapped[str] = mapped_column(String(30), unique=True)
    segment: Mapped[str] = mapped_column(String(20))  # equity|derivatives|mutual_fund
    opened_on: Mapped[date] = mapped_column(Date)
    balance: Mapped[float] = mapped_column(Numeric(18, 2), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Transaction(Base):
    __tablename__ = "Transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("CustomerAccounts.id"))
    traded_on: Mapped[date] = mapped_column(Date)
    side: Mapped[str] = mapped_column(String(4))  # BUY|SELL
    instrument: Mapped[str] = mapped_column(String(30))
    turnover: Mapped[float] = mapped_column(Numeric(18, 2))
    brokerage: Mapped[float] = mapped_column(Numeric(18, 2))
    __table_args__ = (
        CheckConstraint("side in ('BUY','SELL')", name="ck_txn_side"),
        Index("ix_txn_customer_date", "customer_id", "traded_on"),
    )


class CustomerActivity(Base):
    """App logins, research views, funds added, support contacts etc."""
    __tablename__ = "CustomerActivity"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"))
    activity_on: Mapped[date] = mapped_column(Date)
    activity_type: Mapped[str] = mapped_column(String(30))
    __table_args__ = (Index("ix_activity_customer_date", "customer_id", "activity_on"),)


class CustomerSegment(Base):
    __tablename__ = "CustomerSegments"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"))
    as_of: Mapped[date] = mapped_column(Date)
    recency_days: Mapped[int] = mapped_column(Integer)
    frequency: Mapped[int] = mapped_column(Integer)
    monetary: Mapped[float] = mapped_column(Float)
    r_score: Mapped[int] = mapped_column(Integer)
    f_score: Mapped[int] = mapped_column(Integer)
    m_score: Mapped[int] = mapped_column(Integer)
    rfm_segment: Mapped[str] = mapped_column(String(30))
    dormancy_status: Mapped[str] = mapped_column(String(20))
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (Index("ix_seg_customer_current", "customer_id", "is_current"),)


class CustomerPrediction(Base):
    __tablename__ = "CustomerPredictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"))
    model_version_id: Mapped[int] = mapped_column(ForeignKey("AIModelVersions.id"))
    as_of: Mapped[date] = mapped_column(Date)
    reactivation_prob: Mapped[float] = mapped_column(Float)
    priority_score: Mapped[float] = mapped_column(Float)
    clv_estimate: Mapped[float] = mapped_column(Float)
    top_factors: Mapped[dict] = mapped_column(JSON, default=dict)
    value_kind: Mapped[str] = mapped_column(String(12), default="predicted")  # actual|predicted|simulated
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (Index("ix_pred_customer_current", "customer_id", "is_current"),)


# ---------------------------------------------------------------- campaigns
class Campaign(Base):
    __tablename__ = "Campaigns"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    objective: Mapped[str] = mapped_column(String(255), default="")
    channel: Mapped[str] = mapped_column(String(20))
    offer: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|active|completed
    start_date: Mapped[date] = mapped_column(Date, default=date.today)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    cost_per_contact: Mapped[float] = mapped_column(Float, default=0)
    fixed_cost: Mapped[float] = mapped_column(Float, default=0)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class CampaignTarget(Base):
    __tablename__ = "CampaignTargets"
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("Campaigns.id"))
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"))
    advisor_id: Mapped[int | None] = mapped_column(ForeignKey("Advisors.id"), nullable=True)
    is_control: Mapped[bool] = mapped_column(Boolean, default=False)  # holdout group for incrementality
    contacted_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="targeted")
    __table_args__ = (UniqueConstraint("campaign_id", "customer_id", name="uq_target"),)


class CampaignResponse(Base):
    __tablename__ = "CampaignResponses"
    id: Mapped[int] = mapped_column(primary_key=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("CampaignTargets.id"))
    responded_on: Mapped[date] = mapped_column(Date)
    response_type: Mapped[str] = mapped_column(String(30))  # reactivated|interested|declined|no_response
    post_brokerage: Mapped[float] = mapped_column(Numeric(18, 2), default=0)


# ---------------------------------------------------------------- calls / compliance
class Call(Base):
    __tablename__ = "Calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"), index=True)
    advisor_id: Mapped[int] = mapped_column(ForeignKey("Advisors.id"), index=True)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("Campaigns.id"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    duration_sec: Mapped[int] = mapped_column(Integer, default=0)
    audio_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    consent_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="uploaded")  # uploaded|transcribed|analysed|failed
    retention_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CallTranscript(Base):
    __tablename__ = "CallTranscripts"
    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[int] = mapped_column(ForeignKey("Calls.id"), unique=True)
    provider: Mapped[str] = mapped_column(String(40))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    segments: Mapped[list] = mapped_column(EncryptedJSON("transcript.segments"))  # encrypted: [{idx, speaker, start, text}]
    language: Mapped[str] = mapped_column(String(10), default="en")


class CallAnalysis(Base):
    __tablename__ = "CallAnalysis"
    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[int] = mapped_column(ForeignKey("Calls.id"), unique=True)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("AIModelVersions.id"))
    summary: Mapped[str] = mapped_column(EncryptedText("analysis.summary"))
    sentiment: Mapped[str] = mapped_column(String(20))
    quality_score: Mapped[float] = mapped_column(Float)
    overall_risk: Mapped[str] = mapped_column(String(20))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class ComplianceRule(Base):
    """Configurable rules; only 'approved' rules are applied. Approval by Compliance Officer."""
    __tablename__ = "ComplianceRules"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    category: Mapped[str] = mapped_column(String(40))  # mis_selling|misleading_claim|prohibited_statement|...
    description: Mapped[str] = mapped_column(Text)
    patterns: Mapped[list] = mapped_column(JSON)  # lowercase regexes
    severity: Mapped[str] = mapped_column(String(10))  # low|medium|high|critical
    is_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ComplianceAlert(Base):
    __tablename__ = "ComplianceAlerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[int] = mapped_column(ForeignKey("Calls.id"), index=True)
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("ComplianceRules.id"), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    call_timestamp_sec: Mapped[float] = mapped_column(Float, default=0)
    excerpt: Mapped[str] = mapped_column(EncryptedText("alert.excerpt"))
    risk_category: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(10))
    explanation: Mapped[str] = mapped_column(Text)
    detection_source: Mapped[str] = mapped_column(String(20))  # rule|llm|rule+llm
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    validation_status: Mapped[str] = mapped_column(String(60), default="model_flag_unverified")
    review_status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|confirmed|false_positive|escalated
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewer_notes: Mapped[str | None] = mapped_column(EncryptedText("alert.notes"), nullable=True)
    __table_args__ = (Index("ix_alert_review", "review_status", "severity"),)


# ---------------------------------------------------------------- advisor assistant
class AdvisorRecommendation(Base):
    __tablename__ = "AdvisorRecommendations"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"), index=True)
    advisor_id: Mapped[int | None] = mapped_column(ForeignKey("Advisors.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(30))  # engagement|follow_up_draft|call_summary|meeting_summary|query_answer
    content: Mapped[str] = mapped_column(EncryptedText("recommendation.content"))
    sources: Mapped[list] = mapped_column(JSON, default=list)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    approval_status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|approved|rejected|sent
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class OutboundMessage(Base):
    """Delivery attempt log for an approved draft. Deliberately holds no message text or address."""
    __tablename__ = "OutboundMessages"
    id: Mapped[int] = mapped_column(primary_key=True)
    recommendation_id: Mapped[int] = mapped_column(ForeignKey("AdvisorRecommendations.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"), index=True)
    channel: Mapped[str] = mapped_column(String(20))
    provider: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))  # simulated | sent | failed
    provider_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sent_by: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class CustomerInteraction(Base):
    __tablename__ = "CustomerInteractions"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("Customers.id"), index=True)
    advisor_id: Mapped[int | None] = mapped_column(ForeignKey("Advisors.id"), nullable=True)
    call_id: Mapped[int | None] = mapped_column(ForeignKey("Calls.id"), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    channel: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(EncryptedText("interaction.summary"))


class KnowledgeDocument(Base):
    __tablename__ = "KnowledgeDocuments"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(50))
    body: Mapped[str] = mapped_column(Text)
    is_approved: Mapped[bool] = mapped_column(Boolean, default=False)  # only approved docs are retrievable
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


# ---------------------------------------------------------------- platform / governance
class AIModelVersion(Base):
    __tablename__ = "AIModelVersions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    version: Mapped[str] = mapped_column(String(40))
    module: Mapped[str] = mapped_column(String(40))
    algorithm: Mapped[str] = mapped_column(String(80))
    trained_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    train_cutoff: Mapped[date | None] = mapped_column(Date, nullable=True)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)  # REAL measured metrics only
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("name", "version", name="uq_model_ver"),)


class AIUsageLog(Base):
    __tablename__ = "AIUsageLogs"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
    module: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(60))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)  # prompt/output validation block


class AuditLog(Base):
    __tablename__ = "AuditLogs"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)


class Notification(Base):
    __tablename__ = "Notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    target_role: Mapped[str | None] = mapped_column(String(50), nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)


class DomainEvent(Base):
    """Persisted event log (outbox). Modules communicate via these events - never directly."""
    __tablename__ = "DomainEvents"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
    name: Mapped[str] = mapped_column(String(60), index=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("Customers.id"), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    handled: Mapped[bool] = mapped_column(Boolean, default=True)


class SystemConfig(Base):
    __tablename__ = "SystemConfig"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(String(255), default="")


class DriftReport(Base):
    """One drift check of the active model: input/score PSI vs training, plus realised AUC when outcomes have matured."""
    __tablename__ = "DriftReports"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("AIModelVersions.id"), index=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    as_of: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))  # stable | moderate | significant
    max_feature_psi: Mapped[float] = mapped_column(Float)
    score_psi: Mapped[float | None] = mapped_column(Float, nullable=True)
    realised_auc: Mapped[float | None] = mapped_column(Float, nullable=True)
    n_current: Mapped[int] = mapped_column(Integer)
    retrain_recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    triggered_by: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)  # null = scheduled job


class Job(Base):
    """Background work item (see jobs.py). Payload holds ids only - never audio, transcripts or PII."""
    __tablename__ = "Jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | running | succeeded | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime, default=_now)
    locked_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("Users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    __table_args__ = (Index("ix_jobs_pick", "status", "run_after"),)


class RefreshToken(Base):
    """Rotating refresh tokens for cookie sessions. Only a SHA-256 hash is stored. Reusing a rotated (revoked) token
    revokes the whole family: it means the token was stolen or replayed."""
    __tablename__ = "RefreshTokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("Users.id"), index=True)
    family: Mapped[str] = mapped_column(String(36), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    replaced_by: Mapped[int | None] = mapped_column(nullable=True)


class InstanceInfo(Base):
    """Single row that ties this database to ONE dedicated instance (see instance.py). `key_check` is a known string
    encrypted under the instance's field key, so an app started with another instance's keys is refused."""
    __tablename__ = "InstanceInfo"
    id: Mapped[int] = mapped_column(primary_key=True)
    instance_id: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    key_check: Mapped[str] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
