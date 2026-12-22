"""Integration tests for DELETE /api/runs/{run_id} and GET /api/runs/summary."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.main import app
from app.persistence import session as session_module
from app.persistence.models import (
    BillingUsageEvent,
    Evidence,
    Report,
    ResearchRun,
    ResearchTask,
    Source,
)
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard", "model": "gpt-4.1-mini"}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_delete_run_rbac_active_guard_and_cascade() -> None:
    _upgrade()
    asyncio.run(_run(_delete_run_flow()))


def test_runs_summary_counts_citation_coverage_and_rbac() -> None:
    _upgrade()
    asyncio.run(_run(_runs_summary_flow()))


async def _run(coro) -> None:
    try:
        await coro
    finally:
        await _close_pool()


async def _create_seeded_run(
    *,
    user_id: uuid.UUID,
    question: str,
    status: str,
    duration_seconds: int | None = None,
    citation_coverage: tuple[int, int] | None = None,
    with_billing_event: bool = False,
) -> tuple[uuid.UUID, uuid.UUID | None]:
    maker = get_sessionmaker()
    now = datetime.now(timezone.utc)
    started = now - timedelta(seconds=duration_seconds) if duration_seconds is not None else None
    completed = now if duration_seconds is not None and status in {"COMPLETED", "FAILED", "CANCELLED"} else None
    billing_event_id: uuid.UUID | None = None

    async with maker() as session:
        run_id = uuid.uuid4()
        run = ResearchRun(
            id=run_id,
            user_id=user_id,
            question=question,
            status=status,
            configuration=_CONFIG,
            llm_model="gpt-4.1-mini",
            schema_version=1,
            created_at=now,
            updated_at=now,
            started_at=started,
            completed_at=completed,
            current_phase=status.replace("_", " ").title(),
            iteration_count=1,
            tool_call_count=2,
            cost_estimate=Decimal("0.0145"),
            version=1,
        )
        async with session.begin():
            session.add(run)
            await session.flush()

            task = ResearchTask(
                id="research-1",
                run_id=run_id,
                task_type="research",
                title="Primary lookup",
                question=question,
                dependencies=[],
                status="completed",
                attempt_count=1,
                max_attempts=2,
                assigned_worker="researcher",
                created_at=now,
                version=1,
            )
            session.add(task)
            await session.flush()

            source_id = uuid.uuid4()
            session.add(
                Source(
                    id=source_id,
                    run_id=run_id,
                    url=f"https://example.org/{run_id}",
                    title="Primary Doc",
                    domain="example.org",
                    publisher="Example",
                    retrieved_at=now,
                    content_hash=f"hash-{run_id}",
                    excerpt="Relevant excerpt.",
                    fetch_status="ok",
                )
            )
            await session.flush()
            session.add(
                Evidence(
                    id=uuid.uuid4(),
                    run_id=run_id,
                    task_id="research-1",
                    source_id=source_id,
                    claim="Claim text",
                    passage="Passage text",
                    evidence_type="quote",
                    support_status="supported",
                    confidence=Decimal("0.9"),
                    confidence_label="model_estimated",
                    created_at=now,
                )
            )

            if citation_coverage is not None:
                cited, claims = citation_coverage
                report_id = uuid.uuid4()
                session.add(
                    Report(
                        id=report_id,
                        run_id=run_id,
                        markdown="# Report\nBody",
                        structured_sections={
                            "title": "Report",
                            "summary": "Summary",
                            "outline": [],
                            "blocks": [],
                            "limitations": [],
                            "citationCoverage": {"cited": cited, "claims": claims},
                        },
                        citation_map={},
                        created_at=now,
                    )
                )
                await session.flush()
                run.final_report_id = report_id

            if with_billing_event:
                billing_event_id = uuid.uuid4()
                session.add(
                    BillingUsageEvent(
                        id=billing_event_id,
                        user_id=user_id,
                        run_id=run_id,
                        event_type="run_included",
                        delta=1,
                        period_start=now,
                        created_at=now,
                    )
                )
    return run_id, billing_event_id


async def _delete_run_flow() -> None:
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as anon:
        res = await anon.delete(f"/api/runs/{uuid.uuid4()}")
        assert res.status_code == 401

    async with (
        AsyncClient(transport=transport, base_url="http://test") as alice_client,
        AsyncClient(transport=transport, base_url="http://test") as bob_client,
        AsyncClient(transport=transport, base_url="http://test") as admin_client,
    ):
        alice = await authenticate_client(alice_client, role="user")
        await authenticate_client(bob_client, role="user")
        await authenticate_client(admin_client, role="admin")

        alice_id = alice.id
        completed_id, billing_event_id = await _create_seeded_run(
            user_id=alice_id,
            question="Completed run to delete",
            status="COMPLETED",
            duration_seconds=45,
            citation_coverage=(4, 5),
            with_billing_event=True,
        )
        running_id, _ = await _create_seeded_run(
            user_id=alice_id,
            question="Active running run",
            status="RUNNING",
        )
        waiting_id, _ = await _create_seeded_run(
            user_id=alice_id,
            question="Waiting run for admin delete",
            status="WAITING_APPROVAL",
        )

        # Non-owner gets 404 (no IDOR leak).
        assert (await bob_client.delete(f"/api/runs/{completed_id}")).status_code == 404

        # Invalid UUID gets 404.
        assert (await alice_client.delete("/api/runs/not-a-uuid")).status_code == 404

        # Active run cannot be deleted while running (409).
        active_res = await alice_client.delete(f"/api/runs/{running_id}")
        assert active_res.status_code == 409
        assert "Cancel" in active_res.json()["error"]["message"]

        # Owner deletes completed run -> 204, cascaded artifacts removed, billing row kept with run_id=None.
        del_res = await alice_client.delete(f"/api/runs/{completed_id}")
        assert del_res.status_code == 204
        assert (await alice_client.get(f"/api/runs/{completed_id}")).status_code == 404

        maker = get_sessionmaker()
        async with maker() as session:
            assert await session.get(ResearchRun, completed_id) is None
            remaining_reports = list(
                (await session.scalars(select(Report).where(Report.run_id == completed_id))).all()
            )
            assert remaining_reports == []
            remaining_sources = list(
                (await session.scalars(select(Source).where(Source.run_id == completed_id))).all()
            )
            assert remaining_sources == []
            assert billing_event_id is not None
            billing_row = await session.get(BillingUsageEvent, billing_event_id)
            assert billing_row is not None
            assert billing_row.run_id is None

        # Admin can delete another user's non-active waiting run.
        admin_del = await admin_client.delete(f"/api/runs/{waiting_id}")
        assert admin_del.status_code == 204
        assert (await admin_client.get(f"/api/runs/{waiting_id}")).status_code == 404


async def _runs_summary_flow() -> None:
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as anon:
        assert (await anon.get("/api/runs/summary")).status_code == 401

    async with (
        AsyncClient(transport=transport, base_url="http://test") as user_a_client,
        AsyncClient(transport=transport, base_url="http://test") as user_b_client,
        AsyncClient(transport=transport, base_url="http://test") as admin_client,
    ):
        user_a = await authenticate_client(user_a_client, role="user")
        user_b = await authenticate_client(user_b_client, role="user")
        admin = await authenticate_client(admin_client, role="admin")

        user_a_id = user_a.id
        user_b_id = user_b.id
        admin_id = admin.id

        await _create_seeded_run(
            user_id=user_a_id,
            question="A completed 1",
            status="COMPLETED",
            duration_seconds=30,
            citation_coverage=(8, 10),
        )
        await _create_seeded_run(
            user_id=user_a_id,
            question="A completed 2",
            status="COMPLETED",
            duration_seconds=50,
            citation_coverage=(9, 10),
        )
        plan_run_id, _ = await _create_seeded_run(
            user_id=user_a_id,
            question="A waiting plan approval",
            status="WAITING_PLAN_APPROVAL",
        )
        ev_run_id, _ = await _create_seeded_run(
            user_id=user_a_id,
            question="A waiting evidence approval",
            status="WAITING_APPROVAL",
        )
        await _create_seeded_run(
            user_id=user_a_id,
            question="A running",
            status="RUNNING",
        )

        # Separate user B run should never leak into user A summary.
        await _create_seeded_run(
            user_id=user_b_id,
            question="B completed private",
            status="COMPLETED",
            duration_seconds=120,
            citation_coverage=(20, 20),
        )
        await _create_seeded_run(
            user_id=admin_id,
            question="Admin completed",
            status="COMPLETED",
            duration_seconds=60,
            citation_coverage=(5, 5),
        )

        res_a = await user_a_client.get("/api/runs/summary")
        assert res_a.status_code == 200
        body_a = res_a.json()
        assert body_a["totalRuns"] == 5
        assert body_a["completedRuns"] == 2
        assert body_a["activeRuns"] == 1
        assert body_a["pendingReviewCount"] == 2
        assert body_a["pendingPlanApprovalCount"] == 1
        assert body_a["pendingEvidenceApprovalCount"] == 1
        assert body_a["medianDurationMs"] == 40000
        assert body_a["citationCoverage"] == {
            "cited": 17,
            "claims": 20,
            "reportCount": 2,
        }
        pending_ids = {item["id"] for item in body_a["pendingReviewRuns"]}
        assert pending_ids == {str(plan_run_id), str(ev_run_id)}

        # Standard user passing mine=false still only sees their own runs.
        res_a_all = await user_a_client.get("/api/runs/summary?mine=false")
        assert res_a_all.status_code == 200
        assert res_a_all.json()["totalRuns"] == 5

        # Admin with mine=true sees only admin's runs; mine=false includes workspace runs.
        res_admin_mine = await admin_client.get("/api/runs/summary?mine=true")
        assert res_admin_mine.status_code == 200
        assert res_admin_mine.json()["totalRuns"] == 1
        assert res_admin_mine.json()["citationCoverage"] == {
            "cited": 5,
            "claims": 5,
            "reportCount": 1,
        }

        res_admin_all = await admin_client.get("/api/runs/summary?mine=false")
        assert res_admin_all.status_code == 200
        assert res_admin_all.json()["totalRuns"] >= 7
        assert res_admin_all.json()["citationCoverage"]["claims"] >= 45
