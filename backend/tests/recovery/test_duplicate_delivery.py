"""A repeated task delivery stores one output and one committed tool set."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from app.orchestration.coordinator import plan_claimed
from app.orchestration.recovery import committed_tool_calls, deliver_task
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


def test_duplicate_delivery_keeps_one_result() -> None:
    _upgrade()
    import app.persistence.session as session_module

    session_module._shared = None
    asyncio.run(_duplicate())


async def _duplicate() -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(question="Deliver the task twice.", configuration=_CONFIG)
        run_id = run.id
        claimed = await repo.claim_created(run_id)
        assert claimed is not None
        await plan_claimed(
            session,
            claimed.id,
            claimed.version,
            claimed.question,
            dict(claimed.configuration),
        )
        if session.in_transaction():
            await session.commit()
        first = await deliver_task(session, run_id, "research-1")
        stored = await committed_tool_calls(session, run_id, "research-1")
        second = await deliver_task(session, run_id, "research-1")
        again = await committed_tool_calls(session, run_id, "research-1")
    assert first is not None and first == second
    assert stored > 0
    assert again == stored
