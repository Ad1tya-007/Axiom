"""Add prompt_guard_events table for admin guardrail audit telemetry.

Revision ID: 0007_prompt_guard_events
Revises: 0006_auth_users_sessions
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_prompt_guard_events"
down_revision: str | None = "0006_auth_users_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "prompt_guard_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("layer", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("prompt_sha256", sa.String(length=64), nullable=False),
        sa.Column("prompt_preview", sa.String(length=160), nullable=True),
        sa.Column("matched_rule", sa.String(length=128), nullable=True),
        sa.Column("error_summary", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "latency_ms >= 0",
            name="ck_prompt_guard_events_latency_nonneg",
        ),
        sa.CheckConstraint(
            "mode IN ('enforce', 'shadow', 'off')",
            name="ck_prompt_guard_events_mode",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_prompt_guard_events_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_prompt_guard_events_created_at_id",
        "prompt_guard_events",
        ["created_at", "id"],
    )
    op.create_index(
        "ix_prompt_guard_events_decision_created_at",
        "prompt_guard_events",
        ["decision", "created_at"],
    )
    op.create_index(
        "ix_prompt_guard_events_user_id_created_at",
        "prompt_guard_events",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_prompt_guard_events_reason",
        "prompt_guard_events",
        ["reason"],
    )
    op.create_index(
        "ix_prompt_guard_events_prompt_sha256",
        "prompt_guard_events",
        ["prompt_sha256"],
    )


def downgrade() -> None:
    op.drop_index("ix_prompt_guard_events_prompt_sha256", table_name="prompt_guard_events")
    op.drop_index("ix_prompt_guard_events_reason", table_name="prompt_guard_events")
    op.drop_index(
        "ix_prompt_guard_events_user_id_created_at",
        table_name="prompt_guard_events",
    )
    op.drop_index(
        "ix_prompt_guard_events_decision_created_at",
        table_name="prompt_guard_events",
    )
    op.drop_index(
        "ix_prompt_guard_events_created_at_id",
        table_name="prompt_guard_events",
    )
    op.drop_table("prompt_guard_events")
