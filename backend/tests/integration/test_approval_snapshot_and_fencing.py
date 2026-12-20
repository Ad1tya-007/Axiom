"""Approval snapshot binding, pinned synthesis, zombie-worker fencing, cross-attempt tool replay, and revision critic reset."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.agents.critic import critique
from app.agents.synthesizer import Draft, write_report
from app.domain.budgets import Budget, ErrorClass
from app.domain.schemas import RunConfig
from app.main import app
from app.orchestration.checkpointing import open_checkpointer
from app.orchestration.coordinator import plan_claimed, run_research
from app.orchestration.graph import build_graph
from app.persistence import session as session_module
from app.persistence.models import Evidence, Report, Source
from app.persistence.repositories import (
    NewEvidence,
    NewSource,
    ResearchRepository,
    TransitionConflict,
)
from app.persistence.session import get_sessionmaker
from app.tools.gateway import ToolError, ToolGateway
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


async def _run(coro) -> None:
    try:
        await coro
    finally:
        await _close_pool()


async def _planned_run(question: str) -> uuid.UUID:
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


async def _gated_run(question: str) -> uuid.UUID:
    run_id = await _planned_run(question)
    maker = get_sessionmaker()
    async with maker() as session:
        await run_research(session, run_id)
        await critique(session, run_id)
        opened = await ResearchRepository(session).submit_for_approval(run_id)
        assert opened is not None
    return run_id


def test_approval_binds_snapshot_and_rejects_stale_or_drifted_hash() -> None:
    _upgrade()
    asyncio.run(_run(_approval_snapshot_scenario()))


async def _approval_snapshot_scenario() -> None:
    run_id = await _gated_run("Is approval bound to an evidence snapshot?")
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        approvals = await repo.list_approvals(run_id)
        sources = await repo.list_sources(run_id)
        evidence = await repo.list_evidence(run_id)
    assert len(approvals) == 1
    pending = approvals[0]
    assert pending.evidence_snapshot_hash is not None
    assert len(pending.evidence_snapshot_hash) == 64
    assert set(pending.snapshot_source_ids or []) == {str(item.id) for item in sources}
    assert set(pending.snapshot_evidence_ids or []) == {str(item.id) for item in evidence}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        detail = (await client.get(f"/api/runs/{run_id}")).json()
        snapshot_hash = detail["approval"]["snapshotHash"]
        assert snapshot_hash == pending.evidence_snapshot_hash

        stale = await client.post(
            f"/api/runs/{run_id}/approve",
            json={"note": "stale", "snapshotHash": "0" * 64},
        )
        assert stale.status_code == 409
        still_waiting = (await client.get(f"/api/runs/{run_id}")).json()
        assert still_waiting["backendStatus"] == "WAITING_APPROVAL"

        approved = await client.post(
            f"/api/runs/{run_id}/approve",
            json={"note": "verified", "snapshotHash": snapshot_hash},
        )
        assert approved.status_code == 200
        body = approved.json()
        assert body["backendStatus"] == "SYNTHESIZING"
        assert body["approval"]["snapshotHash"] == snapshot_hash

    # Out-of-band DB drift while WAITING_APPROVAL must cause /approve to 409.
    drifted_run = await _gated_run("Detect evidence mutation before approve.")
    async with maker() as session:
        repo = ResearchRepository(session)
        approval_before = (await repo.list_approvals(drifted_run))[0]
        original_hash = approval_before.evidence_snapshot_hash
        assert original_hash is not None
        first_ev = (await repo.list_evidence(drifted_run))[0]
        first_ev_id = first_ev.id
        if session.in_transaction():
            await session.commit()
        async with session.begin():
            row = await session.get(Evidence, first_ev_id)
            assert row is not None
            row.passage = "tampered passage after approval gate opened"

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        with_hash = await client.post(
            f"/api/runs/{drifted_run}/approve",
            json={"note": "ok", "snapshotHash": original_hash},
        )
        assert with_hash.status_code == 409
        without_hash = await client.post(
            f"/api/runs/{drifted_run}/approve",
            json={"note": "ok"},
        )
        assert without_hash.status_code == 409


def test_synthesis_pins_to_approved_snapshot_and_fails_on_drift() -> None:
    _upgrade()
    asyncio.run(_run(_pinned_synthesis_scenario()))


async def _pinned_synthesis_scenario() -> None:
    maker = get_sessionmaker()

    # 1. Extra unapproved source/evidence inserted out-of-band is ignored by pinned synthesis.
    extra_run = await _gated_run("Pinned synthesis ignores unapproved extra rows.")
    rogue_source_id = uuid.uuid4()
    async with maker() as session:
        repo = ResearchRepository(session)
        await repo.approve_run(extra_run, "approved")
        approved_ids = set((await repo.get_approved_approval(extra_run)).snapshot_source_ids or [])
        if session.in_transaction():
            await session.commit()
        async with session.begin():
            now = datetime.now(timezone.utc)
            session.add(
                Source(
                    id=rogue_source_id,
                    run_id=extra_run,
                    url="https://evil.example/unapproved",
                    canonical_url="https://evil.example/unapproved",
                    title="Unapproved late source",
                    domain="evil.example",
                    publisher="Evil",
                    retrieved_at=now,
                    content_hash="rogue-hash",
                    excerpt="Unapproved late passage.",
                    fetch_status="ok",
                )
            )
            await session.flush()
            session.add(
                Evidence(
                    id=uuid.uuid4(),
                    run_id=extra_run,
                    task_id="research-1",
                    source_id=rogue_source_id,
                    claim="Unapproved claim",
                    passage="Unapproved late passage.",
                    evidence_type="quote",
                    support_status="supported",
                    confidence=Decimal("0.8"),
                    confidence_label="model_estimated",
                    created_at=now,
                )
            )
        assert await write_report(session, extra_run) is True
        completed = await repo.get_run(extra_run)
        assert completed.status == "COMPLETED"
        assert completed.final_report_id is not None
        report = await session.get(Report, completed.final_report_id)
        assert report is not None
        assert str(rogue_source_id) not in report.citation_map
        assert "Unapproved late passage." not in report.markdown
        assert set(report.citation_map.keys()) == approved_ids

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        presented = (await client.get(f"/api/runs/{extra_run}/report")).json()
        assert str(rogue_source_id) not in {item["id"] for item in presented["sources"]}

    # 2. Mutating a pinned row before write_report fails synthesis cleanly.
    pre_drift = await _gated_run("Detect pinned evidence drift before synthesis.")
    async with maker() as session:
        repo = ResearchRepository(session)
        await repo.approve_run(pre_drift, "approved")
        target_id = (await repo.list_evidence(pre_drift))[0].id
        if session.in_transaction():
            await session.commit()
        async with session.begin():
            row = await session.get(Evidence, target_id)
            assert row is not None
            row.passage = "mutated before synthesis"
        assert await write_report(session, pre_drift) is False
        failed = await repo.get_run(pre_drift)
        assert failed.status == "FAILED"
        assert "evidence snapshot mismatch" in (failed.error_summary or "")
        assert failed.final_report_id is None
        count = await session.scalar(select(func.count()).select_from(Report).where(Report.run_id == pre_drift))
        assert int(count or 0) == 0

    # 3. Mutating a pinned row during drafting is caught inside complete_with_report.
    mid_drift = await _gated_run("Detect pinned evidence drift before report commit.")
    async with maker() as session:
        repo = ResearchRepository(session)
        await repo.approve_run(mid_drift, "approved")
        sources = await repo.list_sources(mid_drift)
        target_id = (await repo.list_evidence(mid_drift))[0].id
        first_source_id = str(sources[0].id)
        if session.in_transaction():
            await session.commit()

        class _MutatingProvider:
            def complete_structured(self, schema: object, messages: object, *, fault: str | None = None) -> Draft:
                del schema, messages, fault
                # Mutate the pinned evidence row in a separate sync-like DB call via subprocess-free loop?
                # Instead, mutate via a fresh sync psycopg connection while write_report is drafting.
                import psycopg
                from app.orchestration.checkpointing import psycopg_url

                with psycopg.connect(psycopg_url()) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE evidence SET passage = %s WHERE id = %s",
                            ("mutated mid-synthesis", target_id),
                        )
                    conn.commit()
                cite = "{{" + first_source_id + "}}"
                return Draft(
                    title="Mid-drift report",
                    summary=f"Summary {cite}",
                    markdown=f"# Mid-drift report\n\nSummary {cite}\n",
                    blocks=[
                        {"type": "heading", "id": "summary", "text": "Executive summary"},
                        {"type": "paragraph", "text": f"Summary {cite}"},
                    ],
                    limitations=["This run was simulated."],
                )

        assert await write_report(session, mid_drift, provider=_MutatingProvider()) is False
        failed = await repo.get_run(mid_drift)
        assert failed.status == "FAILED"
        assert "evidence snapshot mismatch" in (failed.error_summary or "")
        assert failed.final_report_id is None
        count = await session.scalar(select(func.count()).select_from(Report).where(Report.run_id == mid_drift))
        assert int(count or 0) == 0


def test_stale_zombie_worker_is_fenced_after_lease_reclaim_and_approval() -> None:
    _upgrade()
    asyncio.run(_run(_zombie_worker_scenario()))


async def _zombie_worker_scenario() -> None:
    run_id = await _planned_run("Can a zombie worker overwrite evidence after lease expiry?")
    maker = get_sessionmaker()
    t0 = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    lease = timedelta(seconds=60)

    async with maker() as session:
        repo = ResearchRepository(session)
        zombie = await repo.claim_research_task(run_id, "research-1", now=t0, lease=lease)
        assert zombie is not None
        zombie_attempt = zombie.attempt_count
        zombie_version = zombie.version

        # Lease expires; Worker 2 reclaims research-1 with a new attempt & version.
        worker2 = await repo.claim_research_task(
            run_id, "research-1", now=t0 + timedelta(seconds=61), lease=lease
        )
        assert worker2 is not None
        worker2_attempt = worker2.attempt_count
        worker2_version = worker2.version
        assert worker2_attempt == zombie_attempt + 1
        assert worker2_version == zombie_version + 1

        # Stale Worker 1 is fenced out even while the run is still RUNNING.
        budget = Budget.from_config(RunConfig(**_CONFIG), started_at=t0)
        gateway = ToolGateway(
            session,
            budget,
            tools={"calculate": lambda payload: {"result": payload}},
            sleeper=lambda _s: None,
        )
        with pytest.raises(TransitionConflict):
            await gateway.call(
                "calculate",
                "1+1",
                run_id=run_id,
                task_id="research-1",
                attempt=zombie_attempt,
                expected_version=zombie_version,
            )
        with pytest.raises(TransitionConflict):
            await repo.commit_task_success(
                run_id=run_id,
                task_id="research-1",
                output={"summary": "zombie"},
                sources=[
                    NewSource(
                        url="https://zombie.example/late",
                        canonical_url=None,
                        title="Zombie",
                        domain="zombie.example",
                        publisher="Zombie",
                        content_hash="z",
                        excerpt="zombie snippet",
                        fetch_status="blocked",
                    )
                ],
                evidence=[
                    NewEvidence(
                        source_index=0,
                        claim="zombie",
                        passage="zombie snippet",
                        evidence_type="quote",
                        support_status="snippet_only",
                        confidence=Decimal("0.8"),
                    )
                ],
                expected_attempt=zombie_attempt,
                expected_version=zombie_version,
            )
        with pytest.raises(TransitionConflict):
            await repo.fail_task(
                run_id,
                "research-1",
                {"class": "transient", "message": "zombie fail"},
                expected_attempt=zombie_attempt,
                expected_version=zombie_version,
            )

        # Finish Worker 2's research + critic + open approval gate.
        await repo.commit_task_success(
            run_id=run_id,
            task_id="research-1",
            output={"summary": "worker2"},
            sources=[
                NewSource(
                    url="https://good.example/1",
                    canonical_url="https://good.example/1",
                    title="Good",
                    domain="good.example",
                    publisher="Good",
                    content_hash="good-hash",
                    excerpt="good passage",
                    fetch_status="ok",
                )
            ],
            evidence=[
                NewEvidence(
                    source_index=0,
                    claim="good claim",
                    passage="good passage",
                    evidence_type="quote",
                    support_status="supported",
                    confidence=Decimal("0.8"),
                )
            ],
            expected_attempt=worker2_attempt,
            expected_version=worker2_version,
        )
        await run_research(session, run_id)
        await critique(session, run_id)
        assert await repo.submit_for_approval(run_id) is not None

        sources_at_gate = await repo.count_sources(run_id)
        evidence_at_gate = await repo.count_evidence(run_id)
        some_ev_id = (await repo.list_evidence(run_id))[0].id
        if session.in_transaction():
            await session.commit()

        # While WAITING_APPROVAL, late commits, tool calls, fail_task, and set_evidence_support are rejected.
        for label in ("WAITING_APPROVAL", "SYNTHESIZING"):
            if label == "SYNTHESIZING":
                await repo.approve_run(run_id, "approved")
            with pytest.raises(TransitionConflict):
                await repo.commit_task_success(
                    run_id=run_id,
                    task_id="research-1",
                    output={"summary": f"late-{label}"},
                    sources=[
                        NewSource(
                            url=f"https://zombie.example/{label.lower()}",
                            canonical_url=None,
                            title="Late",
                            domain="zombie.example",
                            publisher="Zombie",
                            content_hash="late",
                            excerpt="late passage",
                            fetch_status="blocked",
                        )
                    ],
                    evidence=[
                        NewEvidence(
                            source_index=0,
                            claim="late",
                            passage="late passage",
                            evidence_type="quote",
                            support_status="snippet_only",
                            confidence=Decimal("0.8"),
                        )
                    ],
                )
            with pytest.raises(TransitionConflict):
                await repo.fail_task(
                    run_id,
                    "research-1",
                    {"class": "transient", "message": "late fail"},
                )
            with pytest.raises(TransitionConflict):
                await repo.set_evidence_support(some_ev_id, "unsupported")
            with pytest.raises(TransitionConflict):
                await gateway.call(
                    "calculate",
                    "2+2",
                    run_id=run_id,
                    task_id="research-1",
                    attempt=worker2_attempt,
                )

        assert await repo.count_sources(run_id) == sources_at_gate
        assert await repo.count_evidence(run_id) == evidence_at_gate


def test_cross_attempt_tool_idempotency_and_transient_retry_lease_release() -> None:
    _upgrade()
    asyncio.run(_run(_cross_attempt_tool_replay_scenario()))


async def _cross_attempt_tool_replay_scenario() -> None:
    run_id = await _planned_run("Does attempt 2 replay committed attempt 1 tool calls?")
    maker = get_sessionmaker()
    t0 = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)
    lease = timedelta(seconds=60)
    search_calls = {"n": 0}
    flaky_calls = {"n": 0}

    def run_search(payload: object) -> list[dict[str, str]]:
        del payload
        search_calls["n"] += 1
        return [
            {
                "url": "https://example.org/committed",
                "title": "Committed hit",
                "snippet": "committed snippet",
                "domain": "example.org",
            }
        ]

    def run_flaky(payload: object) -> dict[str, object]:
        del payload
        flaky_calls["n"] += 1
        if flaky_calls["n"] <= 2:
            raise TimeoutError("transient upstream blip")
        return {"text": "recovered", "fetch_status": "ok"}

    async with maker() as session:
        repo = ResearchRepository(session)
        first_claim = await repo.claim_research_task(run_id, "research-1", now=t0, lease=lease)
        assert first_claim is not None
        first_attempt = first_claim.attempt_count
        first_version = first_claim.version
        budget = Budget.from_config(RunConfig(**_CONFIG), started_at=t0)
        gateway = ToolGateway(
            session,
            budget,
            tools={"web_search": run_search, "fetch_page": run_flaky},
            sleeper=lambda _s: None,
            now=lambda: t0,
        )

        # Attempt 1 commits web_search, then fails transiently on fetch_page.
        first_hits = await gateway.call(
            "web_search",
            {"query": "wal replay", "max_results": 1},
            run_id=run_id,
            task_id="research-1",
            attempt=first_attempt,
            expected_version=first_version,
        )
        assert search_calls["n"] == 1
        with pytest.raises(ToolError) as exc_info:
            await gateway.call(
                "fetch_page",
                {"url": "https://example.org/committed"},
                run_id=run_id,
                task_id="research-1",
                attempt=first_attempt,
                expected_version=first_version,
            )
        assert exc_info.value.error_class is ErrorClass.TRANSIENT

        # Lease expires (or task is reclaimed) -> attempt 2 starts.
        t1 = t0 + timedelta(seconds=10)
        async with session.begin():
            task = await repo.get_task(run_id, "research-1")
            assert task is not None
            task.status = "ready"
            task.lease_expires_at = None
            task.version += 1
        second_claim = await repo.claim_research_task(run_id, "research-1", now=t1, lease=lease)
        assert second_claim is not None
        second_attempt = second_claim.attempt_count
        second_version = second_claim.version
        assert second_attempt == 2

        gateway_retry = ToolGateway(
            session,
            budget,
            tools={"web_search": run_search, "fetch_page": run_flaky},
            sleeper=lambda _s: None,
            now=lambda: t1,
        )
        # Attempt 2 replays web_search from attempt 1 without calling the external search again.
        replayed_hits = await gateway_retry.call(
            "web_search",
            {"query": "wal replay", "max_results": 1},
            run_id=run_id,
            task_id="research-1",
            attempt=second_attempt,
            expected_version=second_version,
        )
        assert replayed_hits == first_hits
        assert search_calls["n"] == 1

        # Attempt 2 retries fetch_page within 60s without GatewayConflict because failure released lease.
        fetched = await gateway_retry.call(
            "fetch_page",
            {"url": "https://example.org/committed"},
            run_id=run_id,
            task_id="research-1",
            attempt=second_attempt,
            expected_version=second_version,
        )
        assert fetched == {"text": "recovered", "fetch_status": "ok"}


def test_revise_resets_critic_and_recomputes_snapshot_before_second_gate() -> None:
    _upgrade()
    asyncio.run(_run(_revision_critic_reset_scenario()))


async def _revision_critic_reset_scenario() -> None:
    run_id = await _gated_run("Does revision re-run the critic and rebind the approval snapshot?")
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        first_approval = (await repo.list_approvals(run_id))[0]
        first_hash = first_approval.evidence_snapshot_hash
        first_critic = await repo.get_task(run_id, "critic")
        assert first_critic is not None and first_critic.status == "completed"
        first_critic_version = first_critic.version
        first_evidence_count = await repo.count_evidence(run_id)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        revised = await client.post(
            f"/api/runs/{run_id}/revise",
            json={"note": "Fetch additional primary evidence on crash recovery bounds."},
        )
        assert revised.status_code == 200
        assert revised.json()["backendStatus"] == "RUNNING"

    async with maker() as session:
        repo = ResearchRepository(session)
        critic_after_revise = await repo.get_task(run_id, "critic")
        assert critic_after_revise is not None
        assert critic_after_revise.status == "queued"
        assert critic_after_revise.output_json is None

    # Drive worker ticks through revision research + re-running critic + reopening approval gate.
    async with open_checkpointer() as saver:
        graph = build_graph(saver)
        for _ in range(8):
            await _drive(saver, graph, str(run_id))
            async with maker() as session:
                status = (await ResearchRepository(session).get_run(run_id)).status
            if status == "WAITING_APPROVAL":
                break

    async with maker() as session:
        repo = ResearchRepository(session)
        run_after = await repo.get_run(run_id)
        assert run_after.status == "WAITING_APPROVAL"
        critic_after = await repo.get_task(run_id, "critic")
        assert critic_after is not None
        assert critic_after.status == "completed"
        assert critic_after.output_json is not None
        assert critic_after.version > first_critic_version
        approvals = await repo.list_approvals(run_id)
        assert len(approvals) == 2
        assert approvals[0].status == "revised"
        second_approval = approvals[1]
        assert second_approval.status == "pending"
        assert second_approval.evidence_snapshot_hash is not None
        assert second_approval.evidence_snapshot_hash != first_hash
        all_evidence = await repo.list_evidence(run_id)
        assert len(all_evidence) > first_evidence_count
        assert set(second_approval.snapshot_evidence_ids or []) == {str(item.id) for item in all_evidence}

    # Approving with the first (stale) hash fails 409; approving with the second hash succeeds and synthesizes.
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        stale = await client.post(
            f"/api/runs/{run_id}/approve",
            json={"note": "stale", "snapshotHash": first_hash},
        )
        assert stale.status_code == 409
        fresh = await client.post(
            f"/api/runs/{run_id}/approve",
            json={"note": "approved revised dossier", "snapshotHash": second_approval.evidence_snapshot_hash},
        )
        assert fresh.status_code == 200
        assert fresh.json()["backendStatus"] == "SYNTHESIZING"

    async with maker() as session:
        assert await write_report(session, run_id) is True
        completed = await ResearchRepository(session).get_run(run_id)
        assert completed.status == "COMPLETED"
        assert completed.final_report_id is not None
