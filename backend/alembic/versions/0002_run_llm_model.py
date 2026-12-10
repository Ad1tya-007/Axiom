"""Store the selected LLM model on research_runs.

Revision ID: 0002_run_llm_model
Revises: 0001_initial
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_run_llm_model"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("research_runs", sa.Column("llm_model", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("research_runs", "llm_model")
