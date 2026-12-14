"""Gateway policy against Postgres."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.domain.budgets import Budget, BudgetExhausted, ErrorClass
from app.domain.schemas import RunConfig
from app.persistence.repositories import ResearchRepository
from app.persistence.session import create_engine, create_sessionmaker
from app.tools.gateway import ToolError, ToolGateway, events_of

BACKEND = Path(__file__).resolve().parents[2]
_READY = False


def _upgrade() -> None:
    global _READY
    if _READY:
        return
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)
    _READY = True


def _budget(level: str = "tight") -> Budget:
    return Budget.from_config(
        RunConfig(depth="survey", sources="mixed", budget=level),
        started_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
    )


async def _gateway(level: str, tools: dict):
    engine = create_engine()
    maker = create_sessionmaker(engine)
    session_cm = maker()
    session = await session_cm.__aenter__()
    repo = ResearchRepository(session)
    run = await repo.create_run(question="gateway", configuration={})
    await repo.create_task(
        run_id=run.id,
        task_id="research-1",
        task_type="research",
        title="Research",
        question="What happened?",
        dependencies=[],
        assigned_worker="researcher",
    )
    async with session.begin():
        stored_run = await repo.get_run(run.id)
        stored_run.status = "RUNNING"
        stored_run.current_phase = "Research"
        task = await repo.get_task(run.id, "research-1")
        assert task is not None
        task.status = "running"
        task.attempt_count = 1
    gateway = ToolGateway(session, _budget(level), tools=tools, sleeper=lambda _seconds: None)
    return engine, session_cm, session, gateway, run.id


def test_unknown_tool_is_permanent_and_does_not_spend_budget() -> None:
    _upgrade()
    asyncio.run(_unknown())


async def _unknown() -> None:
    engine, session_cm, _session, gateway, _run_id = await _gateway("tight", {})
    try:
        budget = gateway.budget
        with pytest.raises(ToolError) as raised:
            await gateway.call("shell", {}, run_id=_run_id, task_id="research-1", attempt=1)
        assert raised.value.error_class is ErrorClass.PERMANENT
        assert budget.tool_calls == 0
    finally:
        await session_cm.__aexit__(None, None, None)
        await engine.dispose()


def test_timeout_is_retried_once_then_recorded_transient() -> None:
    _upgrade()
    asyncio.run(_timeout())


async def _timeout() -> None:
    calls = {"n": 0}

    def explode(_payload):
        calls["n"] += 1
        raise TimeoutError("simulated timeout")

    engine, session_cm, session, gateway, run_id = await _gateway("tight", {"calculate": explode})
    try:
        with pytest.raises(ToolError) as raised:
            await gateway.call("calculate", "1+1", run_id=run_id, task_id="research-1", attempt=1)
        assert calls["n"] == 2
        assert raised.value.error_class is ErrorClass.TRANSIENT
        failed = await events_of(session, run_id, "tool.failed")
        assert failed[-1].payload["error_class"] == "transient"
    finally:
        await session_cm.__aexit__(None, None, None)
        await engine.dispose()


def test_blocked_url_is_not_retried() -> None:
    _upgrade()
    asyncio.run(_blocked())


async def _blocked() -> None:
    calls = {"n": 0}

    def blocked(_payload):
        calls["n"] += 1
        raise ToolError("blocked", ErrorClass.PERMANENT)

    engine, session_cm, session, gateway, run_id = await _gateway("tight", {"fetch_page": blocked})
    try:
        with pytest.raises(ToolError) as raised:
            await gateway.call(
                "fetch_page",
                {"url": "http://127.0.0.1/"},
                run_id=run_id,
                task_id="research-1",
                attempt=1,
            )
        assert calls["n"] == 1
        assert raised.value.error_class is ErrorClass.PERMANENT
        failed = await events_of(session, run_id, "tool.failed")
        assert failed[-1].payload["error_class"] == "permanent"
    finally:
        await session_cm.__aexit__(None, None, None)
        await engine.dispose()


def test_standard_budget_rejects_call_31() -> None:
    _upgrade()
    asyncio.run(_call_31())


async def _call_31() -> None:
    def add(payload):
        return {"result": payload}

    engine, session_cm, session, gateway, run_id = await _gateway("standard", {"calculate": add})
    try:
        for index in range(30):
            await gateway.call(
                "calculate",
                str(index),
                run_id=run_id,
                task_id="research-1",
                attempt=1,
            )
        with pytest.raises(BudgetExhausted) as raised:
            await gateway.call("calculate", "overflow", run_id=run_id, task_id="research-1", attempt=1)
        assert gateway.budget.tool_calls == 30
        assert raised.value.cap == "tool_calls"
        failed = await events_of(session, run_id, "tool.failed")
        assert failed[-1].payload["error_class"] == "budget"
    finally:
        await session_cm.__aexit__(None, None, None)
        await engine.dispose()
