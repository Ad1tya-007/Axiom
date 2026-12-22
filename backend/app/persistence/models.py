"""Normalized tables for runs, evidence, and evaluation results.

JSON columns hold documents that are already structured payloads. They are not
a substitute for the columns beside them.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="ck_users_email_lower"),
        CheckConstraint("role IN ('user', 'admin')", name="ck_users_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    name: Mapped[str | None] = mapped_column(String(120))
    password_hash: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'user'")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OAuthAccount(Base):
    __tablename__ = "oauth_accounts"
    __table_args__ = (
        Index("ix_oauth_accounts_user_id", "user_id"),
        UniqueConstraint(
            "provider", "provider_subject", name="uq_oauth_provider_subject"
        ),
        UniqueConstraint("user_id", "provider", name="uq_oauth_user_provider"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user_id", "user_id"),
        Index("ix_user_sessions_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(256))
    ip_address: Mapped[str | None] = mapped_column(String(64))


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    __table_args__ = (Index("ix_password_reset_tokens_user_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SseTicket(Base):
    __tablename__ = "sse_tickets"
    __table_args__ = (Index("ix_sse_tickets_expires_at", "expires_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ResearchRun(Base):
    __tablename__ = "research_runs"
    __table_args__ = (
        CheckConstraint(
            "parent_run_id IS NULL OR parent_run_id <> id",
            name="ck_research_runs_no_self_parent",
        ),
        Index("ix_research_runs_status", "status"),
        Index("ix_research_runs_user_id", "user_id"),
        Index("ix_research_runs_parent_run_id", "parent_run_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_research_runs_user_id", ondelete="SET NULL"),
    )
    parent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "research_runs.id",
            name="fk_research_runs_parent_run_id",
            ondelete="SET NULL",
        ),
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    llm_model: Mapped[str | None] = mapped_column(String(64))
    schema_version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_phase: Mapped[str] = mapped_column(String(64), nullable=False)
    iteration_count: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_call_count: Mapped[int] = mapped_column(Integer, nullable=False)
    token_count: Mapped[int | None] = mapped_column(Integer)
    cost_estimate: Mapped[Decimal | None] = mapped_column(Numeric)
    error_summary: Mapped[str | None] = mapped_column(Text)
    final_report_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "reports.id",
            use_alter=True,
            name="fk_research_runs_final_report_id",
            ondelete="SET NULL",
        ),
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)


class ResearchTask(Base):
    __tablename__ = "research_tasks"
    __table_args__ = (
        Index("ix_research_tasks_run_id_status", "run_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    task_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    dependencies: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    assigned_worker: Mapped[str] = mapped_column(String(64), nullable=False)
    input_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    output_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    error_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        Index("ix_sources_run_id", "run_id"),
        Index(
            "uq_sources_run_canonical_url",
            "run_id",
            "canonical_url",
            unique=True,
            postgresql_where=text("canonical_url IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(Text, nullable=False)
    publisher: Mapped[str] = mapped_column(Text, nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    fetch_status: Mapped[str] = mapped_column(String(32), nullable=False)
    metadata_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        Index("ix_evidence_run_id", "run_id"),
        CheckConstraint(
            "confidence_label = 'model_estimated'",
            name="ck_evidence_confidence_label",
        ),
        ForeignKeyConstraint(
            ["run_id", "task_id"],
            ["research_tasks.run_id", "research_tasks.id"],
            name="fk_evidence_task",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    passage: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(64), nullable=False)
    support_status: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    confidence_label: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text("'model_estimated'"),
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ExecutionEvent(Base):
    __tablename__ = "execution_events"
    __table_args__ = (
        Index("ix_execution_events_run_id_sequence", "run_id", "sequence", unique=True),
        ForeignKeyConstraint(
            ["run_id", "task_id"],
            ["research_tasks.run_id", "research_tasks.id"],
            name="fk_execution_events_task",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_id: Mapped[str | None] = mapped_column(String(128))
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(64))


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        Index(
            "uq_approvals_one_pending_per_run",
            "run_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    gate_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text("'evidence'"),
    )
    reviewer_instruction: Mapped[str] = mapped_column(Text, nullable=False)
    plan_snapshot_hash: Mapped[str | None] = mapped_column(String(64))
    evidence_snapshot_hash: Mapped[str | None] = mapped_column(String(64))
    snapshot_source_ids: Mapped[list[str] | None] = mapped_column(JSONB)
    snapshot_evidence_ids: Mapped[list[str] | None] = mapped_column(JSONB)
    proposed_payload_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    decision_payload_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    markdown: Mapped[str] = mapped_column(Text, nullable=False)
    structured_sections: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    citation_map: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ReportShareLink(Base):
    __tablename__ = "report_share_links"
    __table_args__ = (
        Index("ix_report_share_links_run_id", "run_id"),
        Index(
            "uq_report_share_links_one_active_per_run",
            "run_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", name="fk_report_share_links_run_id", ondelete="CASCADE"),
        nullable=False,
    )
    report_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reports.id", name="fk_report_share_links_report_id", ondelete="CASCADE"),
        nullable=False,
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_report_share_links_created_by_user_id",
            ondelete="SET NULL",
        ),
    )
    revoked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_report_share_links_revoked_by_user_id",
            ondelete="SET NULL",
        ),
    )
    token: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    suite_version: Mapped[str] = mapped_column(String(64), nullable=False)
    question_id: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    metric_values: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    judge_outputs: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        CheckConstraint(
            "status IN ('started', 'committed')",
            name="ck_tool_calls_status",
        ),
        ForeignKeyConstraint(
            ["run_id", "task_id"],
            ["research_tasks.run_id", "research_tasks.id"],
            name="fk_tool_calls_task",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    request_json: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    response_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    error_class: Mapped[str | None] = mapped_column(String(32))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    cache_hits: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    policy_blocked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PromptGuardEvent(Base):
    __tablename__ = "prompt_guard_events"
    __table_args__ = (
        CheckConstraint(
            "latency_ms >= 0",
            name="ck_prompt_guard_events_latency_nonneg",
        ),
        CheckConstraint(
            "mode IN ('enforce', 'shadow', 'off')",
            name="ck_prompt_guard_events_mode",
        ),
        Index("ix_prompt_guard_events_created_at_id", "created_at", "id"),
        Index("ix_prompt_guard_events_decision_created_at", "decision", "created_at"),
        Index("ix_prompt_guard_events_user_id_created_at", "user_id", "created_at"),
        Index("ix_prompt_guard_events_reason", "reason"),
        Index("ix_prompt_guard_events_prompt_sha256", "prompt_sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_prompt_guard_events_user_id",
            ondelete="SET NULL",
        ),
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    layer: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    model: Mapped[str | None] = mapped_column(String(64))
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    prompt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_preview: Mapped[str | None] = mapped_column(String(160))
    matched_rule: Mapped[str | None] = mapped_column(String(128))
    error_summary: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BillingAccount(Base):
    __tablename__ = "billing_accounts"
    __table_args__ = (
        CheckConstraint(
            "plan_tier IN ('free', 'pro')",
            name="ck_billing_accounts_plan_tier",
        ),
        CheckConstraint(
            "billing_interval IS NULL OR billing_interval IN ('month', 'year')",
            name="ck_billing_accounts_interval",
        ),
        CheckConstraint(
            "subscription_status IN ('free', 'trialing', 'active', 'past_due', 'canceled', 'unpaid', 'incomplete', 'incomplete_expired', 'paused')",
            name="ck_billing_accounts_sub_status",
        ),
        CheckConstraint(
            "credit_balance >= 0",
            name="ck_billing_accounts_credit_balance_nonneg",
        ),
        Index("ix_billing_accounts_plan_tier", "plan_tier"),
        Index("ix_billing_accounts_subscription_status", "subscription_status"),
        Index("ix_billing_accounts_updated_at_id", "updated_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_billing_accounts_user_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    stripe_customer_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    plan_tier: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'free'")
    )
    billing_interval: Mapped[str | None] = mapped_column(String(16))
    subscription_status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'free'")
    )
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    stripe_price_id: Mapped[str | None] = mapped_column(String(64))
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payment_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credit_balance: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_stripe_event_created: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BillingUsagePeriod(Base):
    __tablename__ = "billing_usage_periods"
    __table_args__ = (
        CheckConstraint(
            "runs_used >= 0",
            name="ck_billing_usage_periods_runs_used_nonneg",
        ),
        UniqueConstraint(
            "user_id",
            "period_start",
            "period_end",
            name="uq_billing_usage_periods_user_window",
        ),
        Index("ix_billing_usage_periods_user_period_end", "user_id", "period_end"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_billing_usage_periods_user_id", ondelete="CASCADE"),
        nullable=False,
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    runs_used: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BillingUsageEvent(Base):
    __tablename__ = "billing_usage_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('run_included', 'run_credit')",
            name="ck_billing_usage_events_type",
        ),
        Index("ix_billing_usage_events_user_created_at", "user_id", "created_at"),
        Index(
            "uq_billing_usage_events_run_type",
            "run_id",
            "event_type",
            unique=True,
            postgresql_where=text("run_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_billing_usage_events_user_id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", name="fk_billing_usage_events_run_id", ondelete="SET NULL"),
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BillingCreditLedger(Base):
    __tablename__ = "billing_credit_ledger"
    __table_args__ = (
        CheckConstraint(
            "entry_type IN ('purchase', 'consume', 'refund', 'admin_grant')",
            name="ck_billing_credit_ledger_entry_type",
        ),
        CheckConstraint(
            "balance_after >= 0",
            name="ck_billing_credit_ledger_balance_nonneg",
        ),
        Index("ix_billing_credit_ledger_user_created_at", "user_id", "created_at"),
        Index(
            "uq_billing_credit_ledger_checkout_entry",
            "stripe_checkout_session_id",
            "entry_type",
            unique=True,
            postgresql_where=text("stripe_checkout_session_id IS NOT NULL"),
        ),
        Index(
            "uq_billing_credit_ledger_pi_entry",
            "stripe_payment_intent_id",
            "entry_type",
            unique=True,
            postgresql_where=text(
                "stripe_payment_intent_id IS NOT NULL AND entry_type = 'purchase'"
            ),
        ),
        Index(
            "uq_billing_credit_ledger_charge_refund",
            "stripe_charge_id",
            "stripe_event_id",
            unique=True,
            postgresql_where=text(
                "stripe_charge_id IS NOT NULL AND stripe_event_id IS NOT NULL AND entry_type = 'refund'"
            ),
        ),
        Index(
            "uq_billing_credit_ledger_run_consume",
            "run_id",
            "entry_type",
            unique=True,
            postgresql_where=text("run_id IS NOT NULL AND entry_type = 'consume'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_billing_credit_ledger_user_id", ondelete="CASCADE"),
        nullable=False,
    )
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    pack_code: Mapped[str | None] = mapped_column(String(32))
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_runs.id", name="fk_billing_credit_ledger_run_id", ondelete="SET NULL"),
    )
    stripe_checkout_session_id: Mapped[str | None] = mapped_column(String(128))
    stripe_payment_intent_id: Mapped[str | None] = mapped_column(String(128))
    stripe_charge_id: Mapped[str | None] = mapped_column(String(128))
    stripe_event_id: Mapped[str | None] = mapped_column(String(128))
    note: Mapped[str | None] = mapped_column(String(240))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class StripeWebhookEvent(Base):
    __tablename__ = "stripe_webhook_events"
    __table_args__ = (
        CheckConstraint(
            "status IN ('processing', 'processed', 'ignored', 'failed')",
            name="ck_stripe_webhook_events_status",
        ),
        Index("ix_stripe_webhook_events_status_received_at", "status", "received_at"),
        Index("ix_stripe_webhook_events_type_received_at", "event_type", "received_at"),
        Index("ix_stripe_webhook_events_received_at_id", "received_at", "event_id"),
    )

    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    api_version: Mapped[str | None] = mapped_column(String(64))
    stripe_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    stripe_customer_id: Mapped[str | None] = mapped_column(String(64))
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(64))
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_stripe_webhook_events_user_id", ondelete="SET NULL"),
    )
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    error_summary: Mapped[str | None] = mapped_column(String(400))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GuardrailProfile(Base):
    __tablename__ = "guardrail_profiles"
    __table_args__ = (
        CheckConstraint(
            "default_depth IS NULL OR default_depth IN ('survey', 'standard', 'deep')",
            name="ck_guardrail_profiles_depth",
        ),
        CheckConstraint(
            "default_sources IS NULL OR default_sources IN ('open-web', 'primary', 'mixed')",
            name="ck_guardrail_profiles_sources",
        ),
        CheckConstraint(
            "default_budget IS NULL OR default_budget IN ('tight', 'standard', 'extended')",
            name="ck_guardrail_profiles_budget",
        ),
        CheckConstraint(
            "default_model IS NULL OR default_model IN ('gpt-4o-mini', 'gpt-4.1-mini', 'gpt-4o', 'gpt-4.1')",
            name="ck_guardrail_profiles_model",
        ),
        CheckConstraint(
            "name_normalized = lower(name)",
            name="ck_guardrail_profiles_name_normalized",
        ),
        UniqueConstraint(
            "user_id",
            "name_normalized",
            name="uq_guardrail_profiles_user_name",
        ),
        Index("ix_guardrail_profiles_user_updated_at", "user_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_guardrail_profiles_user_id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    name_normalized: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(String(240))
    allowed_domains: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    blocked_domains: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    default_depth: Mapped[str | None] = mapped_column(String(16))
    default_sources: Mapped[str | None] = mapped_column(String(16))
    default_budget: Mapped[str | None] = mapped_column(String(16))
    default_model: Mapped[str | None] = mapped_column(String(64))
    require_plan_approval: Mapped[bool | None] = mapped_column(Boolean)
    synthesis_guidance: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
