"""Add Stripe billing tables: accounts, usage periods/events, credit ledger, and webhook events.

Revision ID: 0008_stripe_billing
Revises: 0007_prompt_guard_events
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_stripe_billing"
down_revision: str | None = "0007_prompt_guard_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "billing_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("stripe_customer_id", sa.String(length=64), nullable=True),
        sa.Column(
            "plan_tier",
            sa.String(length=32),
            server_default=sa.text("'free'"),
            nullable=False,
        ),
        sa.Column("billing_interval", sa.String(length=16), nullable=True),
        sa.Column(
            "subscription_status",
            sa.String(length=32),
            server_default=sa.text("'free'"),
            nullable=False,
        ),
        sa.Column("stripe_subscription_id", sa.String(length=64), nullable=True),
        sa.Column("stripe_price_id", sa.String(length=64), nullable=True),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "cancel_at_period_end",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "credit_balance",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("last_stripe_event_created", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "plan_tier IN ('free', 'pro')",
            name="ck_billing_accounts_plan_tier",
        ),
        sa.CheckConstraint(
            "billing_interval IS NULL OR billing_interval IN ('month', 'year')",
            name="ck_billing_accounts_interval",
        ),
        sa.CheckConstraint(
            "subscription_status IN ('free', 'trialing', 'active', 'past_due', 'canceled', 'unpaid', 'incomplete', 'incomplete_expired', 'paused')",
            name="ck_billing_accounts_sub_status",
        ),
        sa.CheckConstraint(
            "credit_balance >= 0",
            name="ck_billing_accounts_credit_balance_nonneg",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_billing_accounts_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stripe_customer_id"),
        sa.UniqueConstraint("stripe_subscription_id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index("ix_billing_accounts_plan_tier", "billing_accounts", ["plan_tier"])
    op.create_index(
        "ix_billing_accounts_subscription_status",
        "billing_accounts",
        ["subscription_status"],
    )
    op.create_index(
        "ix_billing_accounts_updated_at_id",
        "billing_accounts",
        ["updated_at", "id"],
    )

    op.create_table(
        "billing_usage_periods",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "runs_used",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "runs_used >= 0",
            name="ck_billing_usage_periods_runs_used_nonneg",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_billing_usage_periods_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "period_start",
            "period_end",
            name="uq_billing_usage_periods_user_window",
        ),
    )
    op.create_index(
        "ix_billing_usage_periods_user_period_end",
        "billing_usage_periods",
        ["user_id", "period_end"],
    )

    op.create_table(
        "billing_usage_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "event_type IN ('run_included', 'run_credit')",
            name="ck_billing_usage_events_type",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["research_runs.id"],
            name="fk_billing_usage_events_run_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_billing_usage_events_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_billing_usage_events_user_created_at",
        "billing_usage_events",
        ["user_id", "created_at"],
    )
    op.create_index(
        "uq_billing_usage_events_run_type",
        "billing_usage_events",
        ["run_id", "event_type"],
        unique=True,
        postgresql_where=sa.text("run_id IS NOT NULL"),
    )

    op.create_table(
        "billing_credit_ledger",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("entry_type", sa.String(length=32), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("balance_after", sa.Integer(), nullable=False),
        sa.Column("pack_code", sa.String(length=32), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("stripe_checkout_session_id", sa.String(length=128), nullable=True),
        sa.Column("stripe_payment_intent_id", sa.String(length=128), nullable=True),
        sa.Column("stripe_charge_id", sa.String(length=128), nullable=True),
        sa.Column("stripe_event_id", sa.String(length=128), nullable=True),
        sa.Column("note", sa.String(length=240), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "entry_type IN ('purchase', 'consume', 'refund', 'admin_grant')",
            name="ck_billing_credit_ledger_entry_type",
        ),
        sa.CheckConstraint(
            "balance_after >= 0",
            name="ck_billing_credit_ledger_balance_nonneg",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["research_runs.id"],
            name="fk_billing_credit_ledger_run_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_billing_credit_ledger_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_billing_credit_ledger_user_created_at",
        "billing_credit_ledger",
        ["user_id", "created_at"],
    )
    op.create_index(
        "uq_billing_credit_ledger_checkout_entry",
        "billing_credit_ledger",
        ["stripe_checkout_session_id", "entry_type"],
        unique=True,
        postgresql_where=sa.text("stripe_checkout_session_id IS NOT NULL"),
    )
    op.create_index(
        "uq_billing_credit_ledger_pi_entry",
        "billing_credit_ledger",
        ["stripe_payment_intent_id", "entry_type"],
        unique=True,
        postgresql_where=sa.text(
            "stripe_payment_intent_id IS NOT NULL AND entry_type = 'purchase'"
        ),
    )
    op.create_index(
        "uq_billing_credit_ledger_charge_refund",
        "billing_credit_ledger",
        ["stripe_charge_id", "stripe_event_id"],
        unique=True,
        postgresql_where=sa.text(
            "stripe_charge_id IS NOT NULL AND stripe_event_id IS NOT NULL AND entry_type = 'refund'"
        ),
    )
    op.create_index(
        "uq_billing_credit_ledger_run_consume",
        "billing_credit_ledger",
        ["run_id", "entry_type"],
        unique=True,
        postgresql_where=sa.text("run_id IS NOT NULL AND entry_type = 'consume'"),
    )

    op.create_table(
        "stripe_webhook_events",
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column("api_version", sa.String(length=64), nullable=True),
        sa.Column("stripe_created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("stripe_customer_id", sa.String(length=64), nullable=True),
        sa.Column("stripe_subscription_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("error_summary", sa.String(length=400), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('processing', 'processed', 'ignored', 'failed')",
            name="ck_stripe_webhook_events_status",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_stripe_webhook_events_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_stripe_webhook_events_status_received_at",
        "stripe_webhook_events",
        ["status", "received_at"],
    )
    op.create_index(
        "ix_stripe_webhook_events_type_received_at",
        "stripe_webhook_events",
        ["event_type", "received_at"],
    )
    op.create_index(
        "ix_stripe_webhook_events_received_at_id",
        "stripe_webhook_events",
        ["received_at", "event_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_stripe_webhook_events_received_at_id", table_name="stripe_webhook_events")
    op.drop_index("ix_stripe_webhook_events_type_received_at", table_name="stripe_webhook_events")
    op.drop_index("ix_stripe_webhook_events_status_received_at", table_name="stripe_webhook_events")
    op.drop_table("stripe_webhook_events")

    op.drop_index("uq_billing_credit_ledger_run_consume", table_name="billing_credit_ledger")
    op.drop_index("uq_billing_credit_ledger_charge_refund", table_name="billing_credit_ledger")
    op.drop_index("uq_billing_credit_ledger_pi_entry", table_name="billing_credit_ledger")
    op.drop_index("uq_billing_credit_ledger_checkout_entry", table_name="billing_credit_ledger")
    op.drop_index("ix_billing_credit_ledger_user_created_at", table_name="billing_credit_ledger")
    op.drop_table("billing_credit_ledger")

    op.drop_index("uq_billing_usage_events_run_type", table_name="billing_usage_events")
    op.drop_index("ix_billing_usage_events_user_created_at", table_name="billing_usage_events")
    op.drop_table("billing_usage_events")

    op.drop_index("ix_billing_usage_periods_user_period_end", table_name="billing_usage_periods")
    op.drop_table("billing_usage_periods")

    op.drop_index("ix_billing_accounts_updated_at_id", table_name="billing_accounts")
    op.drop_index("ix_billing_accounts_subscription_status", table_name="billing_accounts")
    op.drop_index("ix_billing_accounts_plan_tier", table_name="billing_accounts")
    op.drop_table("billing_accounts")
