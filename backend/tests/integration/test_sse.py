"""Activity stream replay. Live and replayed frames share ids."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.events.sse import frames
from app.main import app
from app.orchestration.coordinator import plan_claimed
from app.persistence import session as session_module
from app.persistence.models import ExecutionEvent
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


def test_events_replay_from_the_last_id() -> None:
    _upgrade()
    asyncio.run(_stream())


async def _stream() -> None:
    try:
        await _stream_body()
    finally:
        await _close_pool()


async def _stream_body() -> None:
    run_id = await _running_run()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        missing = await client.get("/api/runs/not-a-uuid/events")
        assert missing.status_code == 404
        assert "text/event-stream" not in missing.headers.get("content-type", "")

        paused = await client.post(f"/api/runs/{run_id}/pause")
        assert paused.status_code == 200
        resumed = await client.post(f"/api/runs/{run_id}/resume")
        assert resumed.status_code == 200

        response = await client.get(f"/api/runs/{run_id}/events", params={"once": "true"})
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        first = response.text
        ids = _frame_ids(first)
        assert ids == sorted(ids)
        assert ids[:4] == [1, 2, 3, 4]
        paused_frame = _frame_by_id(first, 3)
        assert json.loads(paused_frame["data"])["severity"] == "warning"
        assert json.loads(paused_frame["data"])["message"].endswith(".")

        replay = (
            await client.get(
                f"/api/runs/{run_id}/events",
                params={"once": "true"},
                headers={"Last-Event-ID": "3"},
            )
        ).text
        assert _frame_ids(replay)[0] == 4
        assert "\nid: 1\n" not in "\n" + replay
        assert "\nid: 2\n" not in "\n" + replay
        assert "\nid: 3\n" not in "\n" + replay

        maker = get_sessionmaker()
        async with maker() as session:
            before = await _sequences(session, run_id)
        await client.get(f"/api/runs/{run_id}/events", params={"once": "true"})
        await client.get(
            f"/api/runs/{run_id}/events",
            params={"once": "true"},
            headers={"Last-Event-ID": "1"},
        )
        async with maker() as session:
            after = await _sequences(session, run_id)
        assert after == before
        assert after == list(range(1, len(after) + 1))

        stop = asyncio.Event()

        async def _stop_soon() -> None:
            await asyncio.sleep(0.2)
            stop.set()

        asyncio.create_task(_stop_soon())
        comments = []
        async for frame in frames(maker, run_id, 9999, heartbeat=0.05, stop=stop):
            comments.append(frame)
        assert any(frame.startswith(": ping") for frame in comments)


def _frame_ids(text: str) -> list[int]:
    ids = []
    for line in text.splitlines():
        if line.startswith("id: "):
            ids.append(int(line.removeprefix("id: ")))
    return ids


def _frame_by_id(text: str, sequence: int) -> dict[str, str]:
    current: dict[str, str] = {}
    for line in text.splitlines():
        if line == "":
            if current.get("id") == str(sequence):
                return current
            current = {}
            continue
        if line.startswith(":"):
            continue
        key, value = line.split(": ", 1)
        current[key] = value
    raise AssertionError(f"frame {sequence} missing")


async def _sequences(session, run_id) -> list[int]:
    rows = await session.scalars(
        select(ExecutionEvent.sequence).where(ExecutionEvent.run_id == run_id).order_by(ExecutionEvent.sequence)
    )
    return [int(value) for value in rows.all()]


async def _running_run():
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(question="Stream the activity.", configuration=_CONFIG)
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
