"""Integration tests for linked follow-up runs, lineage APIs, auth isolation, and context seeding."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import uuid
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.agents.critic import critique
from app.agents.synthesizer import write_report
from app.main import app
from app.orchestration.coordinator import plan_claimed, run_research
from app.persistence import session as session_module
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_BASE_CONFIG = {
    "depth": "survey",
    "sources": "primary",
    "budget": "tight",
    "model": "gpt-4o-mini",
}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_follow_up_lineage_seeding_and_end_to_end_completion(monkeypatch) -> None:
    monkeypatch.setenv("AXIOM_DEMO_MODE", "true")
    monkeypatch.setenv("BILLING_ENABLED", "false")
    _upgrade()
    asyncio.run(_run(_lineage_and_seeding_flow()))


def test_follow_up_parent_ownership_and_status_guards(monkeypatch) -> None:
    monkeypatch.setenv("AXIOM_DEMO_MODE", "true")
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.setenv("BILLING_FREE_MONTHLY_RUNS", "3")
    _upgrade()
    asyncio.run(_run(_ownership_and_guard_flow()))


async def _run(coro) -> None:
    try:
        await coro
    finally:
        await _close_pool()


async def _complete_run(
    client: AsyncClient,
    run_id: str,
    *,
    exclude_first_source: bool = False,
    critic_extra_issue: str | None = None,
) -> dict[str, object]:
    parsed = uuid.UUID(run_id)
    maker = get_sessionmaker()
    async with maker() as db:
        repo = ResearchRepository(db)
        claimed = await repo.claim_created(parsed)
        assert claimed is not None
        await plan_claimed(
            db,
            claimed.id,
            claimed.version,
            claimed.question,
            dict(claimed.configuration),
        )
        await run_research(db, parsed)
        await critique(db, parsed)
        if db.in_transaction():
            await db.commit()
        if critic_extra_issue:
            async with db.begin():
                refreshed = await repo.get_task(parsed, "critic")
                assert refreshed is not None and isinstance(refreshed.output_json, dict)
                updated = dict(refreshed.output_json)
                unresolved = list(updated.get("unresolved") or [])
                unresolved.append(critic_extra_issue)
                updated["unresolved"] = unresolved
                refreshed.output_json = updated
        if db.in_transaction():
            await db.commit()
        assert await repo.submit_for_approval(parsed) is not None

    detail = (await client.get(f"/api/runs/{run_id}")).json()
    assert detail["backendStatus"] == "WAITING_APPROVAL"
    snapshot_hash = detail["approval"]["snapshotHash"]
    approve_body: dict[str, object] = {"note": "", "snapshotHash": snapshot_hash}
    excluded_id: str | None = None
    if exclude_first_source:
        collected_sources = detail["approval"]["collected"]["sources"]
        assert len(collected_sources) >= 2
        excluded_id = collected_sources[0]["id"]
        approve_body["excludedSourceIds"] = [excluded_id]

    approved = await client.post(f"/api/runs/{run_id}/approve", json=approve_body)
    assert approved.status_code == 200, approved.text

    async with maker() as db:
        assert await write_report(db, parsed) is True

    report_resp = await client.get(f"/api/runs/{run_id}/report")
    assert report_resp.status_code == 200, report_resp.text
    return {"report": report_resp.json(), "excludedSourceId": excluded_id}


async def _lineage_and_seeding_flow() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="user")

        # 1. Create and complete a parent run with an explicit unresolved critic gap and 1 excluded source.
        parent_resp = await client.post(
            "/api/runs",
            json={
                "question": "How does Postgres replay a WAL record after a crash?",
                "config": _BASE_CONFIG,
            },
        )
        assert parent_resp.status_code == 201, parent_resp.text
        parent_data = parent_resp.json()
        parent_id = parent_data["id"]
        assert parent_data["parentRunId"] is None

        completed_parent = await _complete_run(
            client,
            parent_id,
            exclude_first_source=True,
            critic_extra_issue="Compare full_page_writes behavior across copy-on-write filesystems.",
        )
        excluded_source_id = completed_parent["excludedSourceId"]
        parent_report = completed_parent["report"]
        assert len(parent_report["sources"]) >= 2

        # 2. Create a follow-up via POST /api/runs with parentRunId + includeParentSources=True.
        child1_resp = await client.post(
            "/api/runs",
            json={
                "question": "How does full_page_writes affect WAL replay on ZFS vs ext4?",
                "config": {
                    "depth": "survey",
                    "sources": "primary",
                    "budget": "standard",
                    "model": "gpt-4.1-mini",
                    "allowedDomains": ["example.org"],
                },
                "parentRunId": parent_id,
                "includeParentSources": True,
            },
        )
        assert child1_resp.status_code == 201, child1_resp.text
        child1 = child1_resp.json()
        child1_id = child1["id"]

        assert child1["parentRunId"] == parent_id
        assert child1["parentRun"]["id"] == parent_id
        assert child1["parentRun"]["hasReport"] is True
        assert "followUpContext" not in child1["config"]
        ctx1 = child1["followUpContext"]
        assert ctx1["parentRunId"] == parent_id
        assert ctx1["parentQuestion"] == "How does Postgres replay a WAL record after a crash?"
        assert "{{" not in ctx1["parentSummary"]
        assert ctx1["parentSummary"]
        assert any("full_page_writes" in item for item in ctx1["unresolvedIssues"])
        assert ctx1["limitations"]
        assert ctx1["includeParentSources"] is True
        vetted_ids = {item["sourceId"] for item in ctx1["vettedSources"]}
        assert vetted_ids
        # The source excluded by the reviewer at the parent approval gate MUST NOT be carried forward.
        assert excluded_source_id not in vetted_ids

        # 3. Create a second follow-up via POST /api/runs/{id}/follow-up without explicit config.
        child2_resp = await client.post(
            f"/api/runs/{parent_id}/follow-up",
            json={
                "question": "What tuning parameters bound crash recovery time?",
                "includeParentSources": False,
            },
        )
        assert child2_resp.status_code == 201, child2_resp.text
        child2 = child2_resp.json()
        child2_id = child2["id"]
        assert child2["parentRunId"] == parent_id
        assert child2["config"]["depth"] == "survey"
        assert child2["config"]["model"] == "gpt-4o-mini"
        assert child2["followUpContext"]["includeParentSources"] is False
        assert child2["followUpContext"]["vettedSources"] == []

        # 4. Verify parent detail, parent report, and list_runs expose full lineage.
        parent_detail = (await client.get(f"/api/runs/{parent_id}")).json()
        assert parent_detail["followUpCount"] == 2
        assert [item["id"] for item in parent_detail["followUps"]] == [child1_id, child2_id]

        parent_report_after = (await client.get(f"/api/runs/{parent_id}/report")).json()
        assert parent_report_after["parentRunId"] is None
        assert [item["id"] for item in parent_report_after["followUps"]] == [child1_id, child2_id]

        listed = (await client.get("/api/runs?limit=50")).json()["runs"]
        by_id = {item["id"]: item for item in listed}
        assert by_id[parent_id]["followUpCount"] == 2
        assert by_id[child1_id]["parentRunId"] == parent_id
        assert by_id[child1_id]["followUpCount"] == 0

        # 5. Run child1 end-to-end through planning, research, critic, approval, and synthesis.
        completed_child = await _complete_run(client, child1_id)
        child_report = completed_child["report"]
        assert child_report["parentRunId"] == parent_id
        assert child_report["parentRun"]["id"] == parent_id
        assert child_report["followUpContext"]["parentRunId"] == parent_id
        assert child_report["sources"]
        assert child_report["citationCoverage"]["cited"] > 0

        child_trace = (await client.get(f"/api/runs/{child1_id}/trace")).json()
        assert child_trace["run"]["parentRunId"] == parent_id
        assert child_trace["run"]["followUpContext"]["parentRunId"] == parent_id


async def _ownership_and_guard_flow() -> None:
    maker = get_sessionmaker()
    # Create a legacy pre-auth run (user_id IS NULL) to verify non-admins cannot attach to it.
    async with maker() as db:
        legacy_run = await ResearchRepository(db).create_run(
            question="Legacy pre-auth run",
            configuration=_BASE_CONFIG,
            user_id=None,
        )
    legacy_id = str(legacy_run.id)

    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as user_a,
        AsyncClient(transport=transport, base_url="http://test") as user_b,
        AsyncClient(transport=transport, base_url="http://test") as admin_client,
    ):
        await authenticate_client(user_a, role="user")
        await authenticate_client(user_b, role="user")
        await authenticate_client(admin_client, role="admin")

        # User A creates an incomplete run first -> follow-up must return 409 without spending quota.
        incomplete = await user_a.post(
            "/api/runs",
            json={
                "question": "How does SQLite handle WAL checkpoints?",
                "config": _BASE_CONFIG,
            },
        )
        assert incomplete.status_code == 201
        run_a_id = incomplete.json()["id"]

        not_ready = await user_a.post(
            "/api/runs",
            json={
                "question": "Follow up before completion?",
                "config": _BASE_CONFIG,
                "parentRunId": run_a_id,
            },
        )
        assert not_ready.status_code == 409
        assert not_ready.json()["error"]["code"] == "parent_not_completed"

        # Complete User A's run.
        await _complete_run(user_a, run_a_id)

        # User B attempts to link parentRunId to User A's completed run -> 404 (no IDOR leak) & 0 quota used.
        cross_via_runs = await user_b.post(
            "/api/runs",
            json={
                "question": "Attempt cross-user follow-up",
                "config": _BASE_CONFIG,
                "parentRunId": run_a_id,
                "includeParentSources": True,
            },
        )
        assert cross_via_runs.status_code == 404
        assert cross_via_runs.json()["error"]["code"] == "not_found"

        cross_via_route = await user_b.post(
            f"/api/runs/{run_a_id}/follow-up",
            json={"question": "Attempt cross-user follow-up via nested route"},
        )
        assert cross_via_route.status_code == 404

        # Non-existent and legacy NULL parent IDs also return 404 for User B.
        for bad_parent in (str(uuid.uuid4()), "not-a-uuid", legacy_id):
            resp = await user_b.post(
                "/api/runs",
                json={
                    "question": "Attempt invalid parent follow-up",
                    "config": _BASE_CONFIG,
                    "parentRunId": bad_parent,
                },
            )
            assert resp.status_code == 404

        # Verify User B's monthly quota was never decremented by rejected parent checks.
        summary_b = (await user_b.get("/api/billing/summary")).json()
        assert summary_b["usage"]["runsUsed"] == 0

        # Admin can create a follow-up on User A's run, and User A's lineage must NOT leak Admin's run.
        admin_follow_up = await admin_client.post(
            f"/api/runs/{run_a_id}/follow-up",
            json={"question": "Admin audit follow-up on recovery"},
        )
        assert admin_follow_up.status_code == 201
        admin_child_id = admin_follow_up.json()["id"]

        user_a_detail = (await user_a.get(f"/api/runs/{run_a_id}")).json()
        assert all(item["id"] != admin_child_id for item in user_a_detail["followUps"])
        assert user_a_detail["followUpCount"] == 0

        admin_detail = (await admin_client.get(f"/api/runs/{run_a_id}")).json()
        assert any(item["id"] == admin_child_id for item in admin_detail["followUps"])
