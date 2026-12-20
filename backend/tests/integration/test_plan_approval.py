"""Integration and recovery tests for pre-execution plan approval and domain guardrails."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import uuid
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.main import app
from app.orchestration.coordinator import plan_claimed, run_research
from app.persistence import session as session_module
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from app.worker import _recover
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_plan_approval_edit_stale_snapshot_and_execution() -> None:
    _upgrade()
    asyncio.run(_plan_approval_flow())


async def _plan_approval_flow() -> None:
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await authenticate_client(client, role="user")
            created = await client.post(
                "/api/runs",
                json={
                    "question": "How does Postgres replay a WAL record after a crash?",
                    "config": {
                        "depth": "survey",
                        "sources": "primary",
                        "budget": "standard",
                        "requirePlanApproval": True,
                    },
                },
            )
            assert created.status_code == 201
            run_id = uuid.UUID(created.json()["id"])

            maker = get_sessionmaker()
            async with maker() as session:
                repo = ResearchRepository(session)
                claimed = await repo.claim_created(run_id)
                assert claimed is not None
                await plan_claimed(
                    session,
                    claimed.id,
                    claimed.version,
                    claimed.question,
                    dict(claimed.configuration),
                )

            detail = (await client.get(f"/api/runs/{run_id}")).json()
            assert detail["backendStatus"] == "WAITING_PLAN_APPROVAL"
            assert detail["status"] == "awaiting_review"
            assert detail["phase"] == "Awaiting plan approval"
            assert detail["metrics"]["toolCalls"] == 0
            assert detail["metrics"]["toolCallCap"] == 30
            assert detail["approval"]["gate"] == "plan"
            assert detail["approval"]["status"] == "pending"
            plan_hash = detail["approval"]["planSnapshotHash"]
            assert isinstance(plan_hash, str) and len(plan_hash) == 64

            research_tasks = [
                task for task in detail["approval"]["tasks"] if task["taskType"] == "research"
            ]
            assert len(research_tasks) == 3

            graph = (await client.get(f"/api/runs/{run_id}/graph")).json()
            nodes = {node["id"]: node for node in graph["nodes"]}
            assert nodes["supervisor"]["state"] == "waiting_approval"
            for task in research_tasks:
                assert nodes[task["id"]]["state"] == "queued"

            # Worker recovery must not touch or run tasks while waiting for plan approval.
            await _recover(str(run_id))
            async with maker() as session:
                assert (await ResearchRepository(session).get_run(run_id)).status == "WAITING_PLAN_APPROVAL"

            # Stale plan snapshot hash -> 409.
            stale = await client.post(
                f"/api/runs/{run_id}/plan/approve",
                json={"planSnapshotHash": "0" * 64},
            )
            assert stale.status_code == 409

            # Empty task list -> 422.
            empty = await client.post(
                f"/api/runs/{run_id}/plan/approve",
                json={"planSnapshotHash": plan_hash, "tasks": []},
            )
            assert empty.status_code == 422

            # Approve with inline edit on task 1, drop task 3, add a new task, and set allowlist.
            approved = await client.post(
                f"/api/runs/{run_id}/plan/approve",
                json={
                    "planSnapshotHash": plan_hash,
                    "note": "Focus on WAL replay bounds.",
                    "tasks": [
                        {
                            "id": research_tasks[0]["id"],
                            "title": "Edited WAL mechanics",
                            "question": "How does WAL replay apply committed records?",
                        },
                        {
                            "id": research_tasks[1]["id"],
                            "title": research_tasks[1]["title"],
                            "question": research_tasks[1]["question"],
                        },
                        {
                            "title": "Checkpoint recovery lag",
                            "question": "How do checkpoints bound WAL replay duration?",
                        },
                    ],
                    "allowedDomains": ["example.org"],
                },
            )
            assert approved.status_code == 200
            approved_body = approved.json()
            assert approved_body["backendStatus"] == "RUNNING"
            assert approved_body["config"]["allowedDomains"] == ["example.org"]

            # Second approve after leaving WAITING_PLAN_APPROVAL -> 409.
            again = await client.post(
                f"/api/runs/{run_id}/plan/approve",
                json={"planSnapshotHash": plan_hash},
            )
            assert again.status_code == 409

            async with maker() as session:
                repo = ResearchRepository(session)
                tasks = await repo.list_tasks(run_id)
                research_ids = [task.id for task in tasks if task.task_type == "research"]
                assert research_tasks[2]["id"] not in research_ids
                assert len(research_ids) == 3
                edited_first = next(task for task in tasks if task.id == research_tasks[0]["id"])
                assert edited_first.title == "Edited WAL mechanics"
                assert edited_first.status == "ready"
                critic = next(task for task in tasks if task.task_type == "critic")
                assert critic.dependencies == research_ids
                approvals = await repo.list_approvals(run_id)
                plan_approval = next(item for item in approvals if item.gate_type == "plan")
                assert plan_approval.status == "approved"
                assert plan_approval.decision_payload_json is not None
                plan_diff = plan_approval.decision_payload_json["diff"]
                assert research_tasks[2]["id"] in plan_diff["removed"]
                assert len(plan_diff["added"]) == 1
                assert any(item["taskId"] == research_tasks[0]["id"] for item in plan_diff["modified"])

            async with maker() as session:
                await run_research(session, run_id)
            async with maker() as session:
                repo = ResearchRepository(session)
                tasks = await repo.list_tasks(run_id)
                completed_research = [
                    task for task in tasks if task.task_type == "research" and task.status == "completed"
                ]
                assert len(completed_research) == 3
    finally:
        await _close_pool()


def test_replan_loop_and_cap_enforced() -> None:
    _upgrade()
    asyncio.run(_replan_flow())


async def _replan_flow() -> None:
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await authenticate_client(client, role="user")
            created = await client.post(
                "/api/runs",
                json={
                    "question": "Compare SQLite and Postgres for durable queues.",
                    "config": {
                        "depth": "survey",
                        "sources": "primary",
                        "budget": "standard",
                        "requirePlanApproval": True,
                    },
                },
            )
            assert created.status_code == 201
            run_id = uuid.UUID(created.json()["id"])
            maker = get_sessionmaker()

            async def _plan_once() -> dict:
                async with maker() as session:
                    run = await ResearchRepository(session).get_run(run_id)
                if run.status == "CREATED":
                    async with maker() as session:
                        claimed = await ResearchRepository(session).claim_created(run_id)
                        assert claimed is not None
                        run = claimed
                async with maker() as session:
                    await plan_claimed(
                        session,
                        run.id,
                        run.version,
                        run.question,
                        dict(run.configuration),
                    )
                return (await client.get(f"/api/runs/{run_id}")).json()

            first = await _plan_once()
            assert first["backendStatus"] == "WAITING_PLAN_APPROVAL"
            assert first["approval"]["replanCount"] == 0
            assert first["approval"]["maxReplans"] == 2

            # Re-plan #1
            replan_1 = await client.post(
                f"/api/runs/{run_id}/plan/replan",
                json={
                    "note": "Focus more on write concurrency and locking.",
                    "planSnapshotHash": first["approval"]["planSnapshotHash"],
                },
            )
            assert replan_1.status_code == 200
            assert replan_1.json()["backendStatus"] == "PLANNING"

            second = await _plan_once()
            assert second["backendStatus"] == "WAITING_PLAN_APPROVAL"
            assert second["approval"]["replanCount"] == 1

            # Re-plan #2
            replan_2 = await client.post(
                f"/api/runs/{run_id}/plan/replan",
                json={
                    "note": "Include crash recovery comparisons.",
                    "planSnapshotHash": second["approval"]["planSnapshotHash"],
                },
            )
            assert replan_2.status_code == 200
            assert replan_2.json()["backendStatus"] == "PLANNING"

            third = await _plan_once()
            assert third["backendStatus"] == "WAITING_PLAN_APPROVAL"
            assert third["approval"]["replanCount"] == 2

            # Re-plan #3 must be rejected at REPLAN_CAP=2.
            replan_3 = await client.post(
                f"/api/runs/{run_id}/plan/replan",
                json={
                    "note": "One more time.",
                    "planSnapshotHash": third["approval"]["planSnapshotHash"],
                },
            )
            assert replan_3.status_code == 409
            assert "maximum" in replan_3.json()["error"]["message"].lower()
    finally:
        await _close_pool()


def test_domain_guardrails_block_fetch_without_snippet_fallback() -> None:
    _upgrade()
    asyncio.run(_domain_guardrails_flow())


async def _domain_guardrails_flow() -> None:
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await authenticate_client(client, role="user")
            created = await client.post(
                "/api/runs",
                json={
                    "question": "How does Postgres replay a WAL record after a crash?",
                    "config": {
                        "depth": "survey",
                        "sources": "primary",
                        "budget": "standard",
                        "allowedDomains": ["strictly-allowed-only.example"],
                    },
                },
            )
            assert created.status_code == 201
            run_id = uuid.UUID(created.json()["id"])

        maker = get_sessionmaker()
        async with maker() as session:
            repo = ResearchRepository(session)
            claimed = await repo.claim_created(run_id)
            assert claimed is not None
            await plan_claimed(
                session,
                claimed.id,
                claimed.version,
                claimed.question,
                dict(claimed.configuration),
            )

        async with maker() as session:
            await run_research(session, run_id)

        async with maker() as session:
            repo = ResearchRepository(session)
            sources = await repo.list_sources(run_id)
            evidence = await repo.list_evidence(run_id)
            events = await repo.events_after(run_id, 0)
            # Every demo URL is on example.org, which is outside allowedDomains -> ZERO sources/evidence stored.
            assert sources == []
            assert evidence == []
            policy_failures = [
                event
                for event in events
                if event.event_type == "tool.failed" and event.payload.get("policy_blocked") is True
            ]
            assert len(policy_failures) >= 1
    finally:
        await _close_pool()


def test_plan_approval_reconnect_sse_parity() -> None:
    _upgrade()
    asyncio.run(_reconnect_parity_flow())


async def _reconnect_parity_flow() -> None:
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await authenticate_client(client, role="user")
            created = await client.post(
                "/api/runs",
                json={
                    "question": "How does WAL replay preserve committed state?",
                    "config": {
                        "depth": "survey",
                        "sources": "primary",
                        "budget": "standard",
                        "requirePlanApproval": True,
                    },
                },
            )
            assert created.status_code == 201
            run_id = uuid.UUID(created.json()["id"])

            maker = get_sessionmaker()
            async with maker() as session:
                repo = ResearchRepository(session)
                claimed = await repo.claim_created(run_id)
                assert claimed is not None
                await plan_claimed(
                    session,
                    claimed.id,
                    claimed.version,
                    claimed.question,
                    dict(claimed.configuration),
                )

            # Simulate worker restart & fresh client reconnect.
            await _recover(str(run_id))
            detail = (await client.get(f"/api/runs/{run_id}")).json()
            graph = (await client.get(f"/api/runs/{run_id}/graph")).json()
            sse = await client.get(f"/api/runs/{run_id}/events?once=true")
            assert sse.status_code == 200
            messages = []
            for line in sse.text.splitlines():
                if line.startswith("data: "):
                    messages.append(json.loads(line[6:])["message"])

            assert detail["backendStatus"] == "WAITING_PLAN_APPROVAL"
            assert detail["approval"]["gate"] == "plan"
            assert "Plan ready for approval." in messages
            nodes = {node["id"]: node for node in graph["nodes"]}
            assert nodes["supervisor"]["state"] == "waiting_approval"

            approved = await client.post(
                f"/api/runs/{run_id}/plan/approve",
                json={"planSnapshotHash": detail["approval"]["planSnapshotHash"]},
            )
            assert approved.status_code == 200
            assert approved.json()["backendStatus"] == "RUNNING"
    finally:
        await _close_pool()
