"""Close tab during approval, restart worker, reopen tab: same evidence and pending decision."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.agents.critic import critique
from app.orchestration.coordinator import plan_claimed, run_research
from app.orchestration.recovery import recover_run
from app.persistence import session as session_module
from app.persistence.models import ExecutionEvent
from app.persistence.repositories import ResearchRepository, TransitionConflict
from app.persistence.session import get_sessionmaker
from app.presenters.frontend import present_graph
from app.worker import _recover

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _worker(env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-m", "app.worker"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _api_process(port: int, env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def test_close_tab_during_approval_restart_worker_and_reopen_preserves_evidence_and_decision() -> None:
    _upgrade()
    asyncio.run(_run_reconnect_scenario())


def test_evidence_and_graph_source_order_stays_deterministic_after_updates() -> None:
    _upgrade()
    asyncio.run(_run_deterministic_ordering())


async def _run_reconnect_scenario() -> None:
    try:
        await _reconnect_scenario_body()
    finally:
        await _close_pool()


async def _reconnect_scenario_body() -> None:
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["AXIOM_DEMO_MODE"] = "true"

    api = _api_process(port, env)
    worker_one: subprocess.Popen[bytes] | None = None
    worker_two: subprocess.Popen[bytes] | None = None
    try:
        await _wait_health(base_url)

        async with httpx.AsyncClient(base_url=base_url, timeout=15.0) as tab1:
            email = f"reconnect-{uuid.uuid4().hex[:10]}@example.test"
            password = "correct-horse-battery-staple"
            signed_up = await tab1.post(
                "/api/auth/signup",
                json={"email": email, "password": password, "name": "Reconnect Tester"},
            )
            assert signed_up.status_code == 201
            created = await tab1.post(
                "/api/runs",
                json={
                    "question": "How does WAL replay preserve committed state across worker restarts?",
                    "config": _CONFIG,
                },
            )
            assert created.status_code == 201
            run_id = created.json()["id"]
            parsed_id = uuid.UUID(run_id)

            worker_env = env.copy()
            worker_env["AXIOM_RUN_ID"] = run_id
            worker_one = _worker(worker_env)

            await _wait_run_status(tab1, run_id, "WAITING_APPROVAL")

            # Tab 1 inspects the run, graph, and live SSE stream before closing.
            before_detail = (await tab1.get(f"/api/runs/{run_id}")).json()
            before_graph = (await tab1.get(f"/api/runs/{run_id}/graph")).json()

            assert before_detail["backendStatus"] == "WAITING_APPROVAL"
            assert before_detail["status"] == "awaiting_review"
            assert before_detail["phase"] == "Awaiting approval"
            assert before_detail["hasReport"] is False
            assert before_detail["approval"]["status"] == "pending"
            assert before_detail["approval"]["note"] == ""
            assert isinstance(before_detail["approval"].get("snapshotHash"), str)
            assert len(before_detail["approval"]["snapshotHash"]) == 64
            assert before_detail["approval"]["collected"] == before_detail["collected"]
            assert len(before_detail["collected"]["findings"]) == 3
            assert len(before_detail["collected"]["sources"]) >= 3
            assert len(before_detail["collected"]["evidence"]) >= 3
            assert before_detail["collected"]["critic"] is not None
            assert before_detail["collected"]["critic"]["summary"]

            before_nodes = {node["id"]: node for node in before_graph["nodes"]}
            assert before_nodes["critic"]["state"] == "waiting_approval"
            assert before_nodes["synthesis"]["state"] == "queued"

            # Open a live SSE stream (without once=true), read through the pending-approval event,
            # then disconnect as if the user closed the browser tab.
            before_events = await _read_live_sse_until(
                tab1,
                f"/api/runs/{run_id}/events",
                stop_when=lambda event: event["message"] == "Waiting for approval.",
            )
            assert before_events
            before_ids = [int(event["id"]) for event in before_events]
            assert before_ids == list(range(1, len(before_ids) + 1))
            assert before_events[-1]["severity"] == "warning"
            assert before_events[-1]["message"] == "Waiting for approval."

        # Tab 1 is now closed (HTTP client and SSE stream torn down).
        db_before = await _db_snapshot(parsed_id)
        assert db_before["status"] == "WAITING_APPROVAL"
        assert len(db_before["approvals"]) == 1
        assert db_before["approvals"][0]["status"] == "pending"
        assert (
            db_before["approvals"][0]["evidence_snapshot_hash"]
            == before_detail["approval"]["snapshotHash"]
        )

        # Kill worker #1, run recovery explicitly (both global and scoped), then start worker #2
        # and let it complete startup recovery + multiple polling ticks.
        worker_one.kill()
        worker_one.wait(timeout=10)
        worker_one = None

        maker = get_sessionmaker()
        async with maker() as session:
            await recover_run(session, parsed_id)
        await _recover(None)
        await _recover(run_id)

        worker_two = _worker(worker_env)
        await asyncio.sleep(2.5)
        assert worker_two.poll() is None

        # Verify worker restart and recovery did not mutate the WAITING_APPROVAL run at all.
        db_after = await _db_snapshot(parsed_id)
        assert db_after == db_before

        # Tab 2 opens fresh (new HTTP client, empty memory) after the worker has restarted.
        async with httpx.AsyncClient(base_url=base_url, timeout=15.0) as tab2:
            logged_in = await tab2.post(
                "/api/auth/login",
                json={"email": email, "password": password},
            )
            assert logged_in.status_code == 200
            after_detail = (await tab2.get(f"/api/runs/{run_id}")).json()
            after_graph = (await tab2.get(f"/api/runs/{run_id}/graph")).json()
            after_events = await _read_live_sse_until(
                tab2,
                f"/api/runs/{run_id}/events",
                stop_when=lambda event: event["id"] == before_events[-1]["id"],
            )

            # Exact parity for run detail, evidence, sources, findings, critic output,
            # pending approval payload, graph nodes/sources, and replayed SSE events.
            assert after_detail == before_detail
            assert after_graph == before_graph
            assert after_events == before_events

            # Verify no extra frames exist after the last sequence, and cursor resume works.
            last_seq = int(after_events[-1]["id"])
            tail_after = await tab2.get(
                f"/api/runs/{run_id}/events",
                params={"once": "true", "after": str(last_seq)},
            )
            assert tail_after.status_code == 200
            assert _parse_sse_frames(tail_after.text) == []

            midpoint = max(1, last_seq - 2)
            resumed_by_header = await tab2.get(
                f"/api/runs/{run_id}/events",
                params={"once": "true"},
                headers={"Last-Event-ID": str(midpoint)},
            )
            assert [int(e["id"]) for e in _parse_sse_frames(resumed_by_header.text)] == list(
                range(midpoint + 1, last_seq + 1)
            )

            # Verify malformed Last-Event-ID falls back to ?after= rather than replaying from 0.
            resumed_fallback = await tab2.get(
                f"/api/runs/{run_id}/events",
                params={"once": "true", "after": str(midpoint)},
                headers={"Last-Event-ID": "not-a-number"},
            )
            assert [int(e["id"]) for e in _parse_sse_frames(resumed_fallback.text)] == list(
                range(midpoint + 1, last_seq + 1)
            )

            # Finally, confirm the pending decision is still actionable with the
            # re-hydrated snapshot hash and the restarted worker completes synthesis cleanly.
            approved = await tab2.post(
                f"/api/runs/{run_id}/approve",
                json={
                    "note": "Approved after reconnect and worker restart.",
                    "snapshotHash": after_detail["approval"]["snapshotHash"],
                },
            )
            assert approved.status_code == 200
            approved_body = approved.json()
            assert approved_body["backendStatus"] == "SYNTHESIZING"
            assert approved_body["approval"]["status"] == "approved"
            assert approved_body["approval"]["note"] == "Approved after reconnect and worker restart."
            assert approved_body["approval"]["snapshotHash"] == before_detail["approval"]["snapshotHash"]

            await _wait_run_status(tab2, run_id, "COMPLETED")
            completed_detail = (await tab2.get(f"/api/runs/{run_id}")).json()
            assert completed_detail["hasReport"] is True

            post_decision_events = _parse_sse_frames(
                (
                    await tab2.get(
                        f"/api/runs/{run_id}/events",
                        params={"once": "true", "after": str(last_seq)},
                    )
                ).text
            )
            post_messages = [event["message"] for event in post_decision_events]
            assert "Synthesis was approved." in post_messages
            assert "The run completed." in post_messages
            post_ids = [int(event["id"]) for event in post_decision_events]
            assert post_ids == list(range(last_seq + 1, last_seq + 1 + len(post_ids)))
    finally:
        if worker_one is not None and worker_one.poll() is None:
            worker_one.kill()
            worker_one.wait(timeout=10)
        if worker_two is not None and worker_two.poll() is None:
            worker_two.kill()
            worker_two.wait(timeout=10)
        if api.poll() is None:
            api.kill()
            api.wait(timeout=10)


async def _run_deterministic_ordering() -> None:
    try:
        maker = get_sessionmaker()
        async with maker() as session:
            repo = ResearchRepository(session)
            run = await repo.create_run(
                question="Verify deterministic ordering after Postgres updates.",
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

            before_sources = [s.id for s in await repo.list_sources(run_id)]
            before_evidence = [e.id for e in await repo.list_evidence(run_id)]
            before_graph = present_graph(
                await repo.get_run(run_id),
                await repo.list_tasks(run_id),
                await repo.list_sources(run_id),
                await repo.list_evidence(run_id),
            )
            if session.in_transaction():
                await session.commit()

            # Force MVCC tuple movement while RUNNING (before the approval gate fences mutations).
            for ev_id in reversed(before_evidence):
                await repo.set_evidence_support(ev_id, "supported")

            after_sources = [s.id for s in await repo.list_sources(run_id)]
            after_evidence = [e.id for e in await repo.list_evidence(run_id)]
            pinned_sources = [s.id for s in await repo.list_sources_by_ids(run_id, list(reversed(before_sources)))]
            pinned_evidence = [e.id for e in await repo.list_evidence_by_ids(run_id, list(reversed(before_evidence)))]
            after_graph = present_graph(
                await repo.get_run(run_id),
                await repo.list_tasks(run_id),
                await repo.list_sources(run_id),
                await repo.list_evidence(run_id),
            )
            if session.in_transaction():
                await session.commit()

            assert after_sources == before_sources
            assert after_evidence == before_evidence
            assert pinned_sources == before_sources
            assert pinned_evidence == before_evidence
            assert after_graph == before_graph

            # Opening the approval gate preserves the same ordering and fences late evidence mutations.
            assert await repo.submit_for_approval(run_id) is not None
            with pytest.raises(TransitionConflict):
                await repo.set_evidence_support(before_evidence[0], "unsupported")

            gated_sources = [s.id for s in await repo.list_sources(run_id)]
            gated_evidence = [e.id for e in await repo.list_evidence(run_id)]
            gated_graph = present_graph(
                await repo.get_run(run_id),
                await repo.list_tasks(run_id),
                await repo.list_sources(run_id),
                await repo.list_evidence(run_id),
            )

        assert gated_sources == before_sources
        assert gated_evidence == before_evidence
        assert [
            [src["id"] for src in node["sources"]]
            for node in gated_graph["nodes"]
        ] == [
            [src["id"] for src in node["sources"]]
            for node in before_graph["nodes"]
        ]
    finally:
        await _close_pool()


async def _db_snapshot(run_id: uuid.UUID) -> dict[str, object]:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.get_run(run_id)
        tasks = await repo.list_tasks(run_id)
        sources = await repo.list_sources(run_id)
        evidence = await repo.list_evidence(run_id)
        approvals = await repo.list_approvals(run_id)
        sequences = list(
            (
                await session.scalars(
                    select(ExecutionEvent.sequence)
                    .where(ExecutionEvent.run_id == run_id)
                    .order_by(ExecutionEvent.sequence.asc())
                )
            ).all()
        )
    return {
        "status": run.status,
        "version": run.version,
        "current_phase": run.current_phase,
        "updated_at": run.updated_at.isoformat(),
        "iteration_count": run.iteration_count,
        "tool_call_count": run.tool_call_count,
        "tasks": [
            {
                "id": task.id,
                "status": task.status,
                "attempt_count": task.attempt_count,
                "version": task.version,
                "output_json": task.output_json,
            }
            for task in tasks
        ],
        "source_ids": [str(source.id) for source in sources],
        "evidence": [
            {
                "id": str(item.id),
                "task_id": item.task_id,
                "source_id": str(item.source_id),
                "support_status": item.support_status,
                "passage": item.passage,
            }
            for item in evidence
        ],
        "approvals": [
            {
                "id": str(item.id),
                "status": item.status,
                "reviewer_instruction": item.reviewer_instruction,
                "evidence_snapshot_hash": item.evidence_snapshot_hash,
                "snapshot_source_ids": item.snapshot_source_ids,
                "snapshot_evidence_ids": item.snapshot_evidence_ids,
                "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
            }
            for item in approvals
        ],
        "event_sequences": [int(seq) for seq in sequences],
    }


async def _wait_health(base_url: str) -> None:
    deadline = time.time() + 20
    async with httpx.AsyncClient(base_url=base_url, timeout=2.0) as client:
        while time.time() < deadline:
            try:
                response = await client.get("/health")
                if response.status_code == 200:
                    return
            except Exception:
                pass
            await asyncio.sleep(0.2)
    raise AssertionError("API did not become healthy")


async def _wait_run_status(client: httpx.AsyncClient, run_id: str, expected: str) -> None:
    deadline = time.time() + 60
    last_status = None
    while time.time() < deadline:
        response = await client.get(f"/api/runs/{run_id}")
        if response.status_code == 200:
            last_status = response.json()["backendStatus"]
            if last_status == expected:
                return
        await asyncio.sleep(0.2)
    raise AssertionError(f"Run {run_id} never reached {expected} (last={last_status})")


async def _read_live_sse_until(
    client: httpx.AsyncClient,
    path: str,
    *,
    stop_when,
    timeout_seconds: float = 15.0,
) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    seen: set[str] = set()

    async def _consume() -> None:
        async with client.stream("GET", path) as response:
            assert response.status_code == 200
            assert "text/event-stream" in response.headers["content-type"]
            current: dict[str, str] = {}
            async for line in response.aiter_lines():
                if line == "":
                    if "data" in current:
                        payload = json.loads(current["data"])
                        assert current.get("id") == payload["id"]
                        assert payload["id"] not in seen
                        seen.add(payload["id"])
                        events.append(payload)
                        if stop_when(payload):
                            return
                    current = {}
                    continue
                if line.startswith(":"):
                    continue
                if ": " in line:
                    key, value = line.split(": ", 1)
                    current[key] = value

    await asyncio.wait_for(_consume(), timeout=timeout_seconds)
    return events


def _parse_sse_frames(text: str) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    current: dict[str, str] = {}
    for line in text.splitlines():
        if line == "":
            if "data" in current:
                events.append(json.loads(current["data"]))
            current = {}
            continue
        if line.startswith(":"):
            continue
        if ": " in line:
            key, value = line.split(": ", 1)
            current[key] = value
    return events
