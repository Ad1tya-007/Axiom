"""Critic checks against a demo research run. The run stays RUNNING."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from sqlalchemy import func, select

from app.agents.critic import critique, system_prompt
from app.orchestration.coordinator import plan_claimed, run_research
from app.persistence import session as session_module
from app.persistence.models import Approval, Evidence
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from app.presenters.frontend import present_graph

BACKEND = Path(__file__).resolve().parents[2]
QUESTION = "How does Postgres replay a WAL record after a crash?"
FABRICATED = "fabricated citation not in the source"


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_demo_critic_completes_without_waiting_for_approval() -> None:
    _upgrade()
    asyncio.run(_demo())


async def _demo() -> None:
    try:
        await _demo_body()
    finally:
        await _close_pool()


async def _demo_body() -> None:
    run_id = await _researched()
    maker = get_sessionmaker()
    async with maker() as session:
        output = await critique(session, run_id)
        repo = ResearchRepository(session)
        run = await repo.get_run(run_id)
        tasks = await repo.list_tasks(run_id)
        graph = present_graph(run, tasks, await repo.list_sources(run_id), await repo.list_evidence(run_id))
        approvals = await session.scalar(select(func.count()).select_from(Approval).where(Approval.run_id == run_id))
    by_id = {task.id: task for task in tasks}
    assert run.status == "RUNNING"
    assert by_id["critic"].status == "completed"
    assert by_id["synthesis"].status == "queued"
    assert isinstance(output["unresolved"], list)
    assert output["revision_pending"] is False
    assert "untrusted" in system_prompt().lower()
    assert output["messages"][0]["content"].startswith(system_prompt().rstrip())
    assert "Security boundary (nonce=" in output["messages"][0]["content"]
    assert "Untrusted page text" not in output["messages"][0]["content"]
    assert "Untrusted page text" in output["messages"][1]["content"]
    assert {node["id"]: node["state"] for node in graph["nodes"]}["critic"] == "completed"
    assert {node["id"]: node["state"] for node in graph["nodes"]}["synthesis"] == "queued"
    assert int(approvals or 0) == 0


def test_fabricated_citation_is_flagged_and_revised_once() -> None:
    _upgrade()
    asyncio.run(_revised())


async def _revised() -> None:
    try:
        await _revised_body()
    finally:
        await _close_pool()


async def _revised_body() -> None:
    run_id = await _researched()
    maker = get_sessionmaker()

    def request_revision() -> str:
        return "research-1"

    async with maker() as session:
        repo = ResearchRepository(session)
        async with session.begin():
            third = await repo.get_task(run_id, "research-3")
            assert third is not None
            third.status = "running"
        await repo.fail_task(
            run_id,
            "research-3",
            {"class": "permanent", "message": "the source was unreadable"},
        )
        evidence = await repo.list_evidence(run_id)
        target = evidence[0]
        target_id = target.id
        if session.in_transaction():
            await session.commit()
        async with session.begin():
            row = await session.get(Evidence, target_id)
            assert row is not None
            row.passage = FABRICATED
        before = len(evidence)
        first = await critique(session, run_id, revision_for=request_revision)
        evidence = await repo.list_evidence(run_id)
        flagged = next(item for item in evidence if item.id == target_id)
        tasks = await repo.list_tasks(run_id)
        research_ids = [task.id for task in tasks if task.task_type == "research"]
        assert len(evidence) == before
        assert flagged.passage == FABRICATED
        assert flagged.support_status == "unsupported"
        judgment = next(item for item in first["judgments"] if item["evidence_id"] == str(target_id))
        assert judgment["semantic_support"] == "supports"
        assert judgment["support_status"] == "unsupported"
        assert research_ids.count("research-1-revision") == 1
        assert len(research_ids) == 4
        assert next(task for task in tasks if task.id == "critic").status != "completed"
        assert (await repo.get_run(run_id)).status == "RUNNING"
        await run_research(session, run_id)
        second = await critique(session, run_id, revision_for=request_revision)
        tasks = await repo.list_tasks(run_id)
        research_ids = [task.id for task in tasks if task.task_type == "research"]
        run = await repo.get_run(run_id)
        graph = present_graph(run, tasks, await repo.list_sources(run_id), await repo.list_evidence(run_id))
    assert research_ids.count("research-1-revision") == 1
    assert len(research_ids) == 4
    assert "research-1-revision-revision" not in research_ids
    assert next(task for task in tasks if task.id == "critic").status == "completed"
    assert "research-3" in second["summary"]
    assert any("second revision" in issue for issue in second["unresolved"])
    assert any("passage" in issue for issue in second["unresolved"])
    assert run.status == "RUNNING"
    states = {node["id"]: node["state"] for node in graph["nodes"]}
    assert states["critic"] == "completed"
    assert states["synthesis"] == "queued"
    assert states["research-3"] == "failed"


async def _researched():
    maker = get_sessionmaker()
    configuration = {"depth": "survey", "sources": "primary", "budget": "tight"}
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(question=QUESTION, configuration=configuration)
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
        await run_research(session, run_id)
    return run_id
