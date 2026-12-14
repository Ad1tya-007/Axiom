"""Bind approvals to a deterministic evidence snapshot.

Revision ID: 0003_approval_evidence_snapshot
Revises: 0002_run_llm_model
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_approval_evidence_snapshot"
down_revision: str | None = "0002_run_llm_model"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "approvals",
        sa.Column("evidence_snapshot_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "approvals",
        sa.Column("snapshot_source_ids", sa.dialects.postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "approvals",
        sa.Column("snapshot_evidence_ids", sa.dialects.postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("approvals", "snapshot_evidence_ids")
    op.drop_column("approvals", "snapshot_source_ids")
    op.drop_column("approvals", "evidence_snapshot_hash")
