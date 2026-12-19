"""Add approval gate type, plan snapshot hash, and structured decision payloads.

Revision ID: 0004_approval_gates_and_controls
Revises: 0003_approval_evidence_snapshot
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_approval_gates_and_controls"
down_revision: str | None = "0003_approval_evidence_snapshot"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "approvals",
        sa.Column(
            "gate_type",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'evidence'"),
        ),
    )
    op.add_column(
        "approvals",
        sa.Column("plan_snapshot_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "approvals",
        sa.Column("proposed_payload_json", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "approvals",
        sa.Column("decision_payload_json", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("approvals", "decision_payload_json")
    op.drop_column("approvals", "proposed_payload_json")
    op.drop_column("approvals", "plan_snapshot_hash")
    op.drop_column("approvals", "gate_type")
