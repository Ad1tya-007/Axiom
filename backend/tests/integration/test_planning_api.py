"""Create-run API stays CREATED until the worker plans it."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import uuid
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.domain.schemas import Plan, Task
from app.main import app
from app.orchestration.coordinator import plan_claimed
from app.persistence import session as session_module
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_BODY = {
    "question": "How does Postgres replay a WAL record after a crash?",
    "config": {"depth": "survey", "sources": "primary", "budget": "tight"},
}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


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


def _cycle() -> Plan:
    research = ["research-1", "research-2", "research-3"]
    return Plan(
        tasks=[
            _task("research-1", "research", "researcher", ["research-2"]),
            _task("research-2", "research", "researcher", ["research-1"]),
            _task("research-3", "research", "researcher", []),
            _task("critic", "critic", "critic", research),
            _task("synthesis", "synthesis", "synthesizer", ["critic"]),
        ]
    )


class _Cycles:
    def __init__(self) -> None:
        self.calls = 0

    def complete_structured(self, schema: object, messages: object, *, fault: str | None = None) -> Plan:
        del schema, messages, fault
        self.calls += 1
        return _cycle()


def test_create_stays_created_until_the_worker_plans_it() -> None:
    _upgrade()
    asyncio.run(_scenario())


async def _scenario() -> None:
    try:
        await _scenario_body()
    finally:
        await _close_pool()


async def _scenario_body() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        created = await client.post("/api/runs", json=_BODY)
        assert created.status_code == 201
        body = created.json()
        run_id = body["id"]
        uuid.UUID(run_id)
        assert body["status"] == "queued"
        assert body["backendStatus"] == "CREATED"
        assert body["phase"] == "Queued"
        assert body["demoMode"] is True
        assert body["hasReport"] is False
        assert body["startedAt"] is None
        assert body["durationMs"] is None
        assert body["sourceCount"] == 0
        assert body["errorSummary"] is None
        assert body["config"] == _BODY["config"]

        empty = await client.post("/api/runs", json={**_BODY, "question": ""})
        assert empty.status_code == 422
        missing = await client.get("/api/runs/not-a-uuid")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "not_found"

        still = await client.get(f"/api/runs/{run_id}")
        assert still.json()["backendStatus"] == "CREATED"

        maker = get_sessionmaker()
        async with maker() as session:
            claimed = await ResearchRepository(session).claim_created(uuid.UUID(run_id))
            assert claimed is not None
            await plan_claimed(
                session,
                claimed.id,
                claimed.version,
                claimed.question,
                dict(claimed.configuration),
            )

        detail = await client.get(f"/api/runs/{run_id}")
        assert detail.status_code == 200
        planned = detail.json()
        assert planned["backendStatus"] == "RUNNING"
        assert planned["status"] == "running"
        assert planned["phase"] == "Research"
        assert planned["startedAt"] is not None
        assert planned["durationMs"] is None

        graph = await client.get(f"/api/runs/{run_id}/graph")
        payload = graph.json()
        assert payload["runId"] == run_id
        nodes = payload["nodes"]
        assert len(nodes) == 6
        by_id = {node["id"]: node for node in nodes}
        assert set(by_id) == {"supervisor", "research-1", "research-2", "research-3", "critic", "synthesis"}
        assert by_id["supervisor"]["state"] == "completed"
        assert by_id["research-1"]["state"] == "ready"
        assert by_id["research-2"]["state"] == "queued"
        assert by_id["research-3"]["state"] == "queued"
        assert by_id["critic"]["state"] == "queued"
        assert by_id["synthesis"]["state"] == "queued"
        assert all(node["state"] != "running" for node in nodes)
        pairs = {(edge["source"], edge["target"]) for edge in payload["edges"]}
        for task_id in ("research-1", "research-2", "research-3"):
            assert (task_id, "critic") in pairs
        assert ("critic", "synthesis") in pairs

        again = await client.get(f"/api/runs/{run_id}/graph")
        assert [node["id"] for node in again.json()["nodes"]] == [node["id"] for node in nodes]

        held = await client.post("/api/runs", json={**_BODY, "question": "Held until the worker starts."})
        held_id = held.json()["id"]
        assert (await client.get(f"/api/runs/{held_id}")).json()["backendStatus"] == "CREATED"
        async with maker() as session:
            claimed = await ResearchRepository(session).claim_created(uuid.UUID(held_id))
            assert claimed is not None
            await plan_claimed(
                session,
                claimed.id,
                claimed.version,
                claimed.question,
                dict(claimed.configuration),
            )
        assert (await client.get(f"/api/runs/{held_id}")).json()["backendStatus"] == "RUNNING"
        repeat = await client.get(f"/api/runs/{run_id}/graph")
        assert [node["id"] for node in repeat.json()["nodes"]] == [node["id"] for node in nodes]

        seen: list[str] = []
        cursor = None
        for _ in range(20):
            params: dict[str, object] = {"limit": 100}
            if cursor is not None:
                params["cursor"] = cursor
            page = (await client.get("/api/runs", params=params)).json()
            ids = [item["id"] for item in page["runs"]]
            assert not (set(ids) & set(seen))
            seen.extend(ids)
            cursor = page["nextCursor"]
            if cursor is None:
                break
            assert ids
        else:
            raise AssertionError("nextCursor never became null")
        assert seen[0] == held_id
        assert run_id in seen


def test_a_second_claim_does_not_plan_twice() -> None:
    _upgrade()
    asyncio.run(_one_claim())


async def _one_claim() -> None:
    try:
        await _one_claim_body()
    finally:
        await _close_pool()


async def _one_claim_body() -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        run = await ResearchRepository(session).create_run(question="claim once", configuration=_BODY["config"])
        run_id = run.id

    async def claim() -> bool:
        async with maker() as session:
            return await ResearchRepository(session).claim_created(run_id) is not None

    results = await asyncio.gather(claim(), claim())
    assert results.count(True) == 1


def test_invalid_plan_fails_the_run() -> None:
    _upgrade()
    asyncio.run(_invalid_plan())


async def _invalid_plan() -> None:
    try:
        await _invalid_plan_body()
    finally:
        await _close_pool()


async def _invalid_plan_body() -> None:
    provider = _Cycles()
    maker = get_sessionmaker()
    async with maker() as session:
        run = await ResearchRepository(session).create_run(
            question="bad plan", configuration=_BODY["config"]
        )
        run_id = run.id
    async with maker() as session:
        claimed = await ResearchRepository(session).claim_created(run_id)
        assert claimed is not None
        await plan_claimed(
            session,
            claimed.id,
            claimed.version,
            claimed.question,
            dict(claimed.configuration),
            provider=provider,
        )
    assert provider.calls == 2
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        body = (await client.get(f"/api/runs/{run_id}")).json()
    assert body["backendStatus"] == "FAILED"
    assert body["status"] == "failed"
    assert "cycle" in body["errorSummary"]
