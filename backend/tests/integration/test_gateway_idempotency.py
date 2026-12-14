"""Idempotent tool commits against Postgres."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from app.domain.budgets import Budget
from app.domain.schemas import RunConfig
from app.persistence.repositories import ResearchRepository
from app.persistence.session import create_engine, create_sessionmaker
from app.tools.calculate import calculate
from app.tools.gateway import ToolGateway
from app.tools.search import web_search

BACKEND = Path(__file__).resolve().parents[2]
_READY = False


def _upgrade() -> None:
    global _READY
    if _READY:
        return
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)
    _READY = True


def test_repeat_call_returns_the_stored_calculator_result() -> None:
    _upgrade()
    asyncio.run(_calculator_and_search())


async def _calculator_and_search() -> None:
    engine = create_engine()
    maker = create_sessionmaker(engine)
    calc_calls = {"n": 0}
    search_calls = {"n": 0}

    def run_calculate(payload):
        calc_calls["n"] += 1
        return calculate(payload)

    def run_search(payload):
        search_calls["n"] += 1
        return [hit.model_dump() for hit in web_search(payload)]

    try:
        async with maker() as session:
            repo = ResearchRepository(session)
            run = await repo.create_run(question="idempotent", configuration={})
            run_id = run.id
            await repo.create_task(
                run_id=run_id,
                task_id="research-1",
                task_type="research",
                title="Research",
                question="What happened?",
                dependencies=[],
                assigned_worker="researcher",
            )
            async with session.begin():
                stored_run = await repo.get_run(run_id)
                stored_run.status = "RUNNING"
                stored_run.current_phase = "Research"
                task = await repo.get_task(run_id, "research-1")
                assert task is not None
                task.status = "running"
                task.attempt_count = 1
            gateway = ToolGateway(
                session,
                Budget.from_config(
                    RunConfig(depth="survey", sources="mixed", budget="standard"),
                    started_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
                ),
                tools={"calculate": run_calculate, "web_search": run_search},
                sleeper=lambda _seconds: None,
            )
            first = await gateway.call(
                "calculate", "2*(3+4)", run_id=run_id, task_id="research-1", attempt=1
            )
            second = await gateway.call(
                "calculate", "2*(3+4)", run_id=run_id, task_id="research-1", attempt=1
            )
            assert first["result"] == 14
            assert second == first
            assert calc_calls["n"] == 1
            await gateway.call(
                "web_search",
                {"query": "checkpoint replay", "max_results": 1},
                run_id=run_id,
                task_id="research-1",
                attempt=1,
            )
            assert search_calls["n"] == 1
            assert gateway.budget.tool_calls == 2
    finally:
        await engine.dispose()
