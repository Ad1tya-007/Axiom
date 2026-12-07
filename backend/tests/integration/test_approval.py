"""The worker stops for a person after the critic. It does not synthesize."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.agents.critic import critique
from app.main import app
from app.orchestration.coordinator import plan_claimed, run_research
from app.persistence import session as session_module
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}
_OUTLINE = ["summary", "findings", "evidence", "conflict", "limits", "sources"]


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_approval_gate_stops_the_worker_until_a_person_decides() -> None:
    _upgrade()
    asyncio.run(_gate())


async def _gate() -> None:
    try:
        await _gate_body()
    finally:
        await _close_pool()


async def _gate_body() -> None:
    run_id = await _finished_run("What does a WAL replay guarantee after a crash?")
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        assert await repo.submit_for_approval(run_id) is not None
        assert await repo.submit_for_approval(run_id) is None
        approvals = await repo.list_approvals(run_id)
        assert len(approvals) == 1
        assert approvals[0].status == "pending"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        detail = (await client.get(f"/api/runs/{run_id}")).json()
        assert detail["backendStatus"] == "WAITING_APPROVAL"
        assert detail["status"] == "awaiting_review"
        assert detail["phase"] == "Awaiting approval"
        assert detail["hasReport"] is False
        assert detail["approval"]["status"] == "pending"
        assert detail["approval"]["note"] == ""
        assert isinstance(detail["approval"]["unresolved"], list)
        assert [item["id"] for item in detail["approval"]["outline"]] == _OUTLINE

        graph = (await client.get(f"/api/runs/{run_id}/graph")).json()
        nodes = {node["id"]: node for node in graph["nodes"]}
        assert nodes["critic"]["state"] == "waiting_approval"
        assert nodes["synthesis"]["state"] == "queued"
        assert nodes["synthesis"]["output"] is None

        running = await client.post(f"/api/runs/{run_id}/approve", json={"note": "ok"})
        # Still waiting until this call. The response itself is the transition.
        assert running.status_code == 200
        approved = running.json()
        assert approved["backendStatus"] == "SYNTHESIZING"
        assert approved["approval"]["status"] == "approved"
        assert approved["approval"]["note"] == "ok"
        assert approved["hasReport"] is False

        again = await client.post(f"/api/runs/{run_id}/approve", json={"note": ""})
        assert again.status_code == 409

    second = await _finished_run("What does the primary note say about the replay bound?")
    async with maker() as session:
        assert await ResearchRepository(session).submit_for_approval(second) is not None
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        revised = await client.post(
            f"/api/runs/{second}/revise",
            json={"note": "Fetch the primary note that defines the replay bound."},
        )
        assert revised.status_code == 200
        body = revised.json()
        assert body["backendStatus"] == "RUNNING"
        assert body["approval"]["status"] == "revised"
        blocked = await client.post(
            f"/api/runs/{second}/revise",
            json={"note": "Do that again."},
        )
        assert blocked.status_code == 409
        denied = await client.post(f"/api/runs/{second}/approve", json={"note": "ok"})
        assert denied.status_code == 409
        empty = await client.post(f"/api/runs/{second}/revise", json={"note": ""})
        assert empty.status_code == 422

    async with maker() as session:
        tasks = await ResearchRepository(session).list_tasks(second)
    research = [task.id for task in tasks if task.task_type == "research"]
    assert "research-1-revision" in research
    assert len(research) == 4


async def _finished_run(question: str):
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(question=question, configuration=_CONFIG)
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
    return run_id
