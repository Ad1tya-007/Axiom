"""Add telemetry and policy metadata columns to tool_calls.

Revision ID: 0005_tool_call_trace_metadata
Revises: 0004_approval_gates_and_controls
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_tool_call_trace_metadata"
down_revision: str | None = "0004_approval_gates_and_controls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tool_calls",
        sa.Column("latency_ms", sa.Integer(), nullable=True),
    )
    op.add_column(
        "tool_calls",
        sa.Column(
            "retry_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "tool_calls",
        sa.Column(
            "cache_hits",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "tool_calls",
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.add_column(
        "tool_calls",
        sa.Column(
            "policy_blocked",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("tool_calls", "policy_blocked")
    op.drop_column("tool_calls", "error_message")
    op.drop_column("tool_calls", "cache_hits")
    op.drop_column("tool_calls", "retry_count")
    op.drop_column("tool_calls", "latency_ms")
