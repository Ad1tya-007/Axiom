"""Pause, resume, and cancel. Scheduling stops until resume."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.main import app
from app.orchestration.coordinator import plan_claimed, run_research
from app.orchestration.scheduler import research_pass
from app.persistence import session as session_module
from app.persistence.models import ResearchRun
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_pause_resume_and_cancel() -> None:
    _upgrade()
    asyncio.run(_controls())


async def _controls() -> None:
    try:
        await _controls_body()
    finally:
        await _close_pool()


async def _controls_body() -> None:
    run_id = await _planned("How does replay survive a pause?")
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        assert await research_pass(session, run_id=run_id) is True
        if session.in_transaction():
            await session.commit()
        await repo.promote_ready(run_id)
        claimed = await repo.claim_research_task(
            run_id,
            "research-2",
            now=datetime.now(timezone.utc),
            lease=timedelta(seconds=60),
        )
        assert claimed is not None and claimed.status == "running"
        assert claimed.output_json is None
        done = await repo.get_task(run_id, "research-1")
        assert done is not None and done.status == "completed"
        saved = json.dumps(done.output_json, sort_keys=True)
        if session.in_transaction():
            await session.commit()
        before = await repo.count_events(run_id)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        paused = await client.post(f"/api/runs/{run_id}/pause")
        assert paused.status_code == 200
        body = paused.json()
        assert body["status"] == "paused"
        assert body["phase"] == "Paused"
        assert body["backendStatus"] == "PAUSED"
        graph = (await client.get(f"/api/runs/{run_id}/graph")).json()
        assert all(node["state"] != "running" for node in graph["nodes"])
        nodes = {node["id"]: node for node in graph["nodes"]}
        assert nodes["research-1"]["state"] == "completed"
        assert nodes["research-1"]["output"] == json.loads(saved)
        assert nodes["research-2"]["state"] == "ready"
        assert (await client.post(f"/api/runs/{run_id}/pause")).status_code == 409
        resumed = await client.post(f"/api/runs/{run_id}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["backendStatus"] == "RUNNING"
        assert (await client.post(f"/api/runs/{run_id}/resume")).status_code == 409

    async with maker() as session:
        repo = ResearchRepository(session)
        assert await repo.count_events(run_id) >= before + 2
        await run_research(session, run_id)
        again = await repo.get_task(run_id, "research-1")
        assert again is not None
        assert json.dumps(again.output_json, sort_keys=True) == saved
        follow = await repo.get_task(run_id, "research-2")
        assert follow is not None and follow.status == "completed"

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        cancelled = await client.post(f"/api/runs/{run_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert cancelled.json()["backendStatus"] == "CANCELLED"
        assert (await client.post(f"/api/runs/{run_id}/pause")).status_code == 409
        assert (await client.post(f"/api/runs/{run_id}/resume")).status_code == 409
        assert (await client.post(f"/api/runs/{run_id}/cancel")).status_code == 409
        assert (await client.post(f"/api/runs/{run_id}/approve", json={"note": "ok"})).status_code == 409

    waiting = await _planned("Pause is not approval.")
    async with maker() as session:
        async with session.begin():
            stored = await session.get(ResearchRun, waiting)
            assert stored is not None
            stored.status = "WAITING_APPROVAL"
            stored.current_phase = "Awaiting approval"
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        assert (await client.post(f"/api/runs/{waiting}/pause")).status_code == 409
        created = (await client.post("/api/runs", json={"question": "Stop early.", "config": _CONFIG})).json()
        stopped = await client.post(f"/api/runs/{created['id']}/cancel")
        assert stopped.status_code == 200
        assert stopped.json()["backendStatus"] == "CANCELLED"


async def _planned(question: str):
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
    return run_id
