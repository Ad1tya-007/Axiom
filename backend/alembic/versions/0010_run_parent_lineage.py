"""Add parent_run_id lineage column to research_runs.

Revision ID: 0010_run_parent_lineage
Revises: 0009_report_share_links
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_run_parent_lineage"
down_revision: str | None = "0009_report_share_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "research_runs",
        sa.Column("parent_run_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_research_runs_parent_run_id",
        "research_runs",
        "research_runs",
        ["parent_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_research_runs_no_self_parent",
        "research_runs",
        "parent_run_id IS NULL OR parent_run_id <> id",
    )
    op.create_index(
        "ix_research_runs_parent_run_id",
        "research_runs",
        ["parent_run_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_research_runs_parent_run_id", table_name="research_runs")
    op.drop_constraint(
        "ck_research_runs_no_self_parent",
        "research_runs",
        type_="check",
    )
    op.drop_constraint(
        "fk_research_runs_parent_run_id",
        "research_runs",
        type_="foreignkey",
    )
    op.drop_column("research_runs", "parent_run_id")
