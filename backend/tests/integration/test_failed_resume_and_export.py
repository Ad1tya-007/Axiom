"""Export collected evidence from failed runs and resume failed runs without losing work."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.agents.critic import critique
from app.agents.synthesizer import Draft, write_report
from app.domain.schemas import Plan, Task
from app.domain.state_machine import RunStatus
from app.main import app
from app.orchestration.checkpointing import open_checkpointer
from app.orchestration.coordinator import plan_claimed, run_research
from app.orchestration.graph import build_graph
from app.orchestration.scheduler import research_pass
from app.persistence import session as session_module
from app.persistence.models import ResearchRun, ToolCall
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from app.worker import _drive
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


async def _tick(run_id: uuid.UUID) -> None:
    async with open_checkpointer() as saver:
        graph = build_graph(saver)
        await _drive(saver, graph, str(run_id))


def _bad_provider():
    class _Bad:
        def complete_structured(self, schema: object, messages: object, *, fault: str | None = None) -> Draft:
            del schema, messages, fault
            return Draft(
                title="Bad",
                summary="Bad",
                markdown="Unsupported claim {{missing-source}}",
                blocks=[{"type": "paragraph", "text": "Unsupported claim {{missing-source}}"}],
                limitations=[],
            )

    return _Bad()


def _cycle_provider():
    def _task(task_id: str, task_type: str, role: str, dependencies: list[str]) -> Task:
        return Task(
            id=task_id,
            task_type=task_type,
            title=task_id,
            question="What is known?",
            dependencies=dependencies,
            expected_evidence="a cited source",
            assigned_role=role,
        )

    plan = Plan(
        tasks=[
            _task("research-1", "research", "researcher", ["research-2"]),
            _task("research-2", "research", "researcher", ["research-1"]),
            _task("research-3", "research", "researcher", []),
            _task("critic", "critic", "critic", ["research-1", "research-2", "research-3"]),
            _task("synthesis", "synthesis", "synthesizer", ["critic"]),
        ]
    )

    class _Cycles:
        def complete_structured(self, schema: object, messages: object, *, fault: str | None = None) -> Plan:
            del schema, messages, fault
            return plan

    return _Cycles()


async def _run_with_cleanup(coro) -> None:
    try:
        await coro
    finally:
        await _close_pool()


def test_failed_synthesis_exports_collected_data_and_resumes_to_completion() -> None:
    _upgrade()
    asyncio.run(_run_with_cleanup(_failed_synthesis_scenario()))


async def _failed_synthesis_scenario() -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(
            question="How does WAL replay preserve committed durability?",
            configuration=_CONFIG,
        )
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
        await critique(session, run_id)
        assert await repo.submit_for_approval(run_id) is not None
        await repo.approve_run(run_id, "Proceed with synthesis.")
        assert await write_report(session, run_id, provider=_bad_provider()) is False

        before_tasks = {
            task.id: (task.status, task.attempt_count, task.version, json.dumps(task.output_json, sort_keys=True))
            for task in await repo.list_tasks(run_id)
        }
        before_sources = await repo.list_sources(run_id)
        before_evidence = await repo.list_evidence(run_id)
        assert before_sources
        assert before_evidence

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        detail = (await client.get(f"/api/runs/{run_id}")).json()
        assert detail["backendStatus"] == "FAILED"
        assert detail["status"] == "failed"
        assert "citation validation" in (detail["errorSummary"] or "")
        assert detail["hasReport"] is False
        collected = detail["collected"]
        assert len(collected["findings"]) == 3
        assert len(collected["sources"]) == len(before_sources)
        assert len(collected["evidence"]) == len(before_evidence)
        assert collected["critic"] is not None
        assert "messages" not in json.dumps(collected)

        md_download = await client.get(f"/api/runs/{run_id}/collected/download")
        assert md_download.status_code == 200
        assert "text/markdown" in md_download.headers["content-type"]
        assert f'filename="axiom-{run_id}-collected.md"' in md_download.headers["content-disposition"]
        assert "How does WAL replay preserve committed durability?" in md_download.text
        assert "citation validation" in md_download.text
        for source in before_sources:
            assert source.url in md_download.text
            assert source.title in md_download.text
        for item in before_evidence:
            assert item.passage in md_download.text
        assert "messages" not in md_download.text

        json_download = await client.get(f"/api/runs/{run_id}/collected/download?format=json")
        assert json_download.status_code == 200
        assert "application/json" in json_download.headers["content-type"]
        assert f'filename="axiom-{run_id}-collected.json"' in json_download.headers["content-disposition"]
        exported = json_download.json()
        assert exported["run"]["backendStatus"] == "FAILED"
        assert exported["run"]["errorSummary"] == detail["errorSummary"]
        assert len(exported["collected"]["sources"]) == len(before_sources)
        assert len(exported["collected"]["evidence"]) == len(before_evidence)

        resumed = await client.post(f"/api/runs/{run_id}/resume")
        assert resumed.status_code == 200
        resumed_body = resumed.json()
        assert resumed_body["backendStatus"] == "SYNTHESIZING"
        assert resumed_body["status"] == "running"
        assert resumed_body["errorSummary"] is None
        assert resumed_body["completedAt"] is None

        sse = await client.get(f"/api/runs/{run_id}/events", params={"once": "true"})
        assert sse.status_code == 200
        assert "Run resumed after failure." in sse.text

    # Drive worker through LangGraph checkpointer to finish synthesis.
    await _tick(run_id)

    async with maker() as session:
        repo = ResearchRepository(session)
        completed = await repo.get_run(run_id)
        assert completed.status == "COMPLETED"
        assert completed.final_report_id is not None
        assert completed.error_summary is None
        after_tasks = {
            task.id: (task.status, task.attempt_count, task.version, json.dumps(task.output_json, sort_keys=True))
            for task in await repo.list_tasks(run_id)
        }
        for task_id in ("research-1", "research-2", "research-3", "critic"):
            assert after_tasks[task_id] == before_tasks[task_id]
        assert after_tasks["synthesis"][0] == "completed"
        assert len(await repo.list_sources(run_id)) == len(before_sources)
        assert len(await repo.list_evidence(run_id)) == len(before_evidence)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        assert (await client.get(f"/api/runs/{run_id}/report")).status_code == 200
        assert (await client.post(f"/api/runs/{run_id}/resume")).status_code == 409


def test_failed_research_task_resumes_only_unfinished_tasks() -> None:
    _upgrade()
    asyncio.run(_run_with_cleanup(_failed_research_scenario()))


async def _failed_research_scenario() -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(
            question="How do leases prevent duplicate research work?",
            configuration=_CONFIG,
        )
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
        assert await research_pass(session, run_id=run_id) is True
        if session.in_transaction():
            await session.commit()
        done_one = await repo.get_task(run_id, "research-1")
        assert done_one is not None and done_one.status == "completed"
        saved_one = (
            done_one.status,
            done_one.attempt_count,
            done_one.version,
            json.dumps(done_one.output_json, sort_keys=True),
        )
        first_sources = await repo.list_sources(run_id)
        assert first_sources
        if session.in_transaction():
            await session.commit()

        # Simulate research-2 failing mid-tool-call with an uncommitted ToolCall row.
        await repo.promote_ready(run_id)
        claimed_two = await repo.claim_research_task(
            run_id,
            "research-2",
            now=datetime.now(timezone.utc),
            lease=timedelta(seconds=60),
        )
        assert claimed_two is not None
        async with session.begin():
            session.add(
                ToolCall(
                    id=uuid.uuid4(),
                    run_id=run_id,
                    task_id="research-2",
                    attempt=1,
                    tool_name="web_search",
                    idempotency_key=f"{run_id}:research-2:1:web_search:stale",
                    status="started",
                    request_json={"payload": "{}"},
                    created_at=datetime.now(timezone.utc),
                )
            )
        await repo.fail_task(
            run_id,
            "research-2",
            {"class": "transient", "message": "upstream timeout"},
        )
        current = await repo.get_run(run_id)
        if session.in_transaction():
            await session.commit()
        await repo.fail_run(run_id, RunStatus.RUNNING, current.version, "research-2 timed out")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        detail = (await client.get(f"/api/runs/{run_id}")).json()
        assert detail["backendStatus"] == "FAILED"
        assert len(detail["collected"]["sources"]) == len(first_sources)
        md = (await client.get(f"/api/runs/{run_id}/collected/download")).text
        assert "research-2 timed out" in md
        assert first_sources[0].url in md

        resumed = await client.post(f"/api/runs/{run_id}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["backendStatus"] == "RUNNING"
        assert resumed.json()["errorSummary"] is None

    async with maker() as session:
        repo = ResearchRepository(session)
        t1 = await repo.get_task(run_id, "research-1")
        t2 = await repo.get_task(run_id, "research-2")
        assert t1 is not None and t1.status == "completed"
        assert t2 is not None and t2.status == "ready"
        assert t2.attempt_count == 0
        assert t2.error_json is None

    for _ in range(6):
        await _tick(run_id)
        async with maker() as session:
            status = (await ResearchRepository(session).get_run(run_id)).status
        if status == "WAITING_APPROVAL":
            break

    async with maker() as session:
        repo = ResearchRepository(session)
        run_after = await repo.get_run(run_id)
        assert run_after.status == "WAITING_APPROVAL"
        t1_after = await repo.get_task(run_id, "research-1")
        t2_after = await repo.get_task(run_id, "research-2")
        t3_after = await repo.get_task(run_id, "research-3")
        critic_after = await repo.get_task(run_id, "critic")
        assert t1_after is not None
        assert (
            t1_after.status,
            t1_after.attempt_count,
            t1_after.version,
            json.dumps(t1_after.output_json, sort_keys=True),
        ) == saved_one
        assert t2_after is not None and t2_after.status == "completed"
        assert t3_after is not None and t3_after.status == "completed"
        assert critic_after is not None and critic_after.status == "completed"


def test_failed_planning_resumes_past_stale_checkpoint(monkeypatch) -> None:
    _upgrade()
    asyncio.run(_run_with_cleanup(_failed_planning_scenario(monkeypatch)))


async def _failed_planning_scenario(monkeypatch) -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        run = await ResearchRepository(session).create_run(
            question="Can a run recover if planning fails?",
            configuration=_CONFIG,
        )
        run_id = run.id

    # First worker tick fails planning inside LangGraph, leaving a checkpoint at END.
    bad = _cycle_provider()
    monkeypatch.setattr("app.agents.supervisor.get_provider", lambda **_kwargs: bad)
    await _tick(run_id)

    async with maker() as session:
        repo = ResearchRepository(session)
        failed = await repo.get_run(run_id)
        assert failed.status == "FAILED"
        assert await repo.list_tasks(run_id) == []

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        detail = (await client.get(f"/api/runs/{run_id}")).json()
        assert detail["backendStatus"] == "FAILED"
        assert detail["collected"] == {"findings": [], "sources": [], "evidence": [], "critic": None}
        md = await client.get(f"/api/runs/{run_id}/collected/download")
        assert md.status_code == 200
        assert "Can a run recover if planning fails?" in md.text
        assert "cycle" in md.text

        # Restore default demo provider and resume.
        monkeypatch.undo()
        resumed = await client.post(f"/api/runs/{run_id}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["backendStatus"] == "CREATED"
        assert resumed.json()["errorSummary"] is None

    for _ in range(6):
        await _tick(run_id)
        async with maker() as session:
            status = (await ResearchRepository(session).get_run(run_id)).status
        if status == "WAITING_APPROVAL":
            break

    async with maker() as session:
        repo = ResearchRepository(session)
        ready = await repo.get_run(run_id)
        assert ready.status == "WAITING_APPROVAL"
        tasks = await repo.list_tasks(run_id)
        assert len([t for t in tasks if t.task_type == "research" and t.status == "completed"]) == 3


def test_failed_run_with_pending_approval_and_expired_wall_clock_resumes_cleanly() -> None:
    _upgrade()
    asyncio.run(_run_with_cleanup(_pending_approval_and_wall_clock_scenario()))


async def _pending_approval_and_wall_clock_scenario() -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(
            question="Does a pending approval survive failure resume?",
            configuration=_CONFIG,
        )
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
        await critique(session, run_id)
        assert await repo.submit_for_approval(run_id) is not None
        old_start = datetime.now(timezone.utc) - timedelta(minutes=25)
        async with session.begin():
            stored = await session.get(ResearchRun, run_id)
            assert stored is not None
            stored.status = "FAILED"
            stored.current_phase = "Failed"
            stored.error_summary = "Wall-clock budget exhausted after 10 minutes."
            stored.started_at = old_start
            stored.completed_at = datetime.now(timezone.utc)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        resumed = await client.post(f"/api/runs/{run_id}/resume")
        assert resumed.status_code == 200
        body = resumed.json()
        assert body["backendStatus"] == "WAITING_APPROVAL"
        assert body["status"] == "awaiting_review"
        assert body["errorSummary"] is None

    async with maker() as session:
        stored = await ResearchRepository(session).get_run(run_id)
        assert stored.started_at is not None
        assert stored.started_at > old_start


def test_resuming_after_repeated_worker_tick_failures_clears_error_and_completes(monkeypatch) -> None:
    _upgrade()
    asyncio.run(_run_with_cleanup(_repeated_tick_failure_resume(monkeypatch)))


async def _repeated_tick_failure_resume(monkeypatch) -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(
            question="Can a run recover after repeated worker tick failures?",
            configuration=_CONFIG,
        )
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
        await critique(session, run_id)
        assert await repo.submit_for_approval(run_id) is not None
        await repo.approve_run(run_id, "approved")

    def boom(*_args, **_kwargs):
        raise RuntimeError("transient upstream 503")

    monkeypatch.setattr("app.orchestration.graph.write_report", boom)
    monkeypatch.setattr("app.agents.synthesizer.write_report", boom)
    await _tick(run_id)
    await _tick(run_id)

    async with maker() as session:
        failed = await ResearchRepository(session).get_run(run_id)
        assert failed.status == "FAILED"

    monkeypatch.undo()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        resumed = await client.post(f"/api/runs/{run_id}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["backendStatus"] == "SYNTHESIZING"

    await _tick(run_id)

    async with maker() as session:
        completed = await ResearchRepository(session).get_run(run_id)
        assert completed.status == "COMPLETED"
        assert completed.final_report_id is not None
        assert completed.error_summary is None

