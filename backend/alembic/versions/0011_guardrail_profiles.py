"""Add user-owned guardrail_profiles table for reusable domain rules and run defaults.

Revision ID: 0011_guardrail_profiles
Revises: 0010_run_parent_lineage
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_guardrail_profiles"
down_revision: str | None = "0010_run_parent_lineage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "guardrail_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("name_normalized", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=240), nullable=True),
        sa.Column("allowed_domains", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("blocked_domains", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("default_depth", sa.String(length=16), nullable=True),
        sa.Column("default_sources", sa.String(length=16), nullable=True),
        sa.Column("default_budget", sa.String(length=16), nullable=True),
        sa.Column("default_model", sa.String(length=64), nullable=True),
        sa.Column("require_plan_approval", sa.Boolean(), nullable=True),
        sa.Column("synthesis_guidance", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "default_depth IS NULL OR default_depth IN ('survey', 'standard', 'deep')",
            name="ck_guardrail_profiles_depth",
        ),
        sa.CheckConstraint(
            "default_sources IS NULL OR default_sources IN ('open-web', 'primary', 'mixed')",
            name="ck_guardrail_profiles_sources",
        ),
        sa.CheckConstraint(
            "default_budget IS NULL OR default_budget IN ('tight', 'standard', 'extended')",
            name="ck_guardrail_profiles_budget",
        ),
        sa.CheckConstraint(
            "default_model IS NULL OR default_model IN ('gpt-4o-mini', 'gpt-4.1-mini', 'gpt-4o', 'gpt-4.1')",
            name="ck_guardrail_profiles_model",
        ),
        sa.CheckConstraint(
            "name_normalized = lower(name)",
            name="ck_guardrail_profiles_name_normalized",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_guardrail_profiles_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "name_normalized",
            name="uq_guardrail_profiles_user_name",
        ),
    )
    op.create_index(
        "ix_guardrail_profiles_user_updated_at",
        "guardrail_profiles",
        ["user_id", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_guardrail_profiles_user_updated_at", table_name="guardrail_profiles")
    op.drop_table("guardrail_profiles")
