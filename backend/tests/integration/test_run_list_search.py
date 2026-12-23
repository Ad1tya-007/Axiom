"""Integration tests for GET /api/runs q/status/model search across full history."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.main import app
from app.persistence import session as session_module
from app.persistence.models import ResearchRun
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


async def _run(coro) -> None:
    try:
        await coro
    finally:
        await _close_pool()


async def _seed_run(
    *,
    user_id: uuid.UUID,
    question: str,
    status: str,
    created_at: datetime,
    model: str = "gpt-4.1-mini",
    run_id: uuid.UUID | None = None,
) -> uuid.UUID:
    maker = get_sessionmaker()
    stored_id = run_id or uuid.uuid4()
    async with maker() as session:
        async with session.begin():
            session.add(
                ResearchRun(
                    id=stored_id,
                    user_id=user_id,
                    question=question,
                    status=status,
                    configuration={
                        "depth": "survey",
                        "sources": "primary",
                        "budget": "standard",
                        "model": model,
                    },
                    llm_model=model,
                    schema_version=1,
                    created_at=created_at,
                    updated_at=created_at,
                    started_at=created_at,
                    completed_at=created_at if status in {"COMPLETED", "FAILED", "CANCELLED"} else None,
                    current_phase=status.replace("_", " ").title(),
                    iteration_count=1,
                    tool_call_count=1,
                    cost_estimate=Decimal("0.0100"),
                    version=1,
                )
            )
    return stored_id


def test_list_runs_searches_full_history_with_filters_and_scope() -> None:
    _upgrade()
    asyncio.run(_run(_search_flow()))


async def _search_flow() -> None:
    suffix = uuid.uuid4().hex[:10]
    now = datetime.now(timezone.utc)
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as owner,
        AsyncClient(transport=transport, base_url="http://test") as other,
        AsyncClient(transport=transport, base_url="http://test") as admin,
    ):
        owner_user = await authenticate_client(owner, role="user")
        other_user = await authenticate_client(other, role="user")
        admin_user = await authenticate_client(admin, role="admin")

        buried_id = await _seed_run(
            user_id=owner_user.id,
            question=f"Ancient WAL replay notes {suffix}",
            status="FAILED",
            created_at=now - timedelta(days=3),
            model="gpt-4.1",
        )
        awaiting_id = await _seed_run(
            user_id=owner_user.id,
            question=f"Needs evidence review {suffix}",
            status="WAITING_APPROVAL",
            created_at=now - timedelta(hours=2),
            model="gpt-4o-mini",
        )
        plan_id = await _seed_run(
            user_id=owner_user.id,
            question=f"Plan gate {suffix}",
            status="WAITING_PLAN_APPROVAL",
            created_at=now - timedelta(hours=1),
            model="gpt-4.1-mini",
        )
        other_id = await _seed_run(
            user_id=other_user.id,
            question=f"Ancient WAL replay notes {suffix}",
            status="FAILED",
            created_at=now - timedelta(days=2),
            model="gpt-4.1",
        )
        admin_own_id = await _seed_run(
            user_id=admin_user.id,
            question=f"Admin owned {suffix}",
            status="COMPLETED",
            created_at=now,
            model="gpt-4o",
        )

        for index in range(21):
            await _seed_run(
                user_id=owner_user.id,
                question=f"Recent filler {index} {suffix}",
                status="COMPLETED",
                created_at=now - timedelta(minutes=index),
                model="gpt-4.1-mini",
            )

        first_page = (await owner.get("/api/runs")).json()
        first_ids = {item["id"] for item in first_page["runs"]}
        assert str(buried_id) not in first_ids
        assert first_page["nextCursor"] is not None

        searched = (await owner.get("/api/runs", params={"q": f"WAL replay notes {suffix}"})).json()
        searched_ids = {item["id"] for item in searched["runs"]}
        assert searched_ids == {str(buried_id)}

        by_id = (await owner.get("/api/runs", params={"q": str(buried_id)[:8]})).json()
        assert str(buried_id) in {item["id"] for item in by_id["runs"]}

        failed = (await owner.get("/api/runs", params={"status": "failed", "q": suffix})).json()
        assert {item["id"] for item in failed["runs"]} == {str(buried_id)}

        awaiting = (
            await owner.get("/api/runs", params={"status": "awaiting_review", "q": suffix})
        ).json()
        assert {item["id"] for item in awaiting["runs"]} == {str(awaiting_id), str(plan_id)}

        modeled = (
            await owner.get("/api/runs", params={"model": "gpt-4.1", "q": suffix})
        ).json()
        assert {item["id"] for item in modeled["runs"]} == {str(buried_id)}

        paged = (
            await owner.get(
                "/api/runs",
                params={"q": f"Recent filler", "status": "completed", "limit": 10},
            )
        ).json()
        assert len(paged["runs"]) == 10
        assert paged["nextCursor"] is not None
        page_two = (
            await owner.get(
                "/api/runs",
                params={
                    "q": "Recent filler",
                    "status": "completed",
                    "limit": 10,
                    "cursor": paged["nextCursor"],
                },
            )
        ).json()
        page_one_ids = {item["id"] for item in paged["runs"]}
        page_two_ids = {item["id"] for item in page_two["runs"]}
        assert page_one_ids.isdisjoint(page_two_ids)
        assert all(item["status"] == "completed" for item in paged["runs"] + page_two["runs"])

        other_search = (
            await other.get("/api/runs", params={"q": f"WAL replay notes {suffix}"})
        ).json()
        assert {item["id"] for item in other_search["runs"]} == {str(other_id)}

        admin_all = (
            await admin.get("/api/runs", params={"q": f"WAL replay notes {suffix}"})
        ).json()
        assert {item["id"] for item in admin_all["runs"]} == {str(buried_id), str(other_id)}

        admin_mine = (
            await admin.get(
                "/api/runs",
                params={"q": suffix, "mine": "true", "limit": 100},
            )
        ).json()
        admin_mine_ids = {item["id"] for item in admin_mine["runs"]}
        assert str(admin_own_id) in admin_mine_ids
        assert str(buried_id) not in admin_mine_ids
        assert str(other_id) not in admin_mine_ids

        invalid_status = await owner.get("/api/runs", params={"status": "archived"})
        assert invalid_status.status_code == 422
        invalid_model = await owner.get("/api/runs", params={"model": "gpt-3.5"})
        assert invalid_model.status_code == 422
        too_long = await owner.get("/api/runs", params={"q": "x" * 201})
        assert too_long.status_code == 422
