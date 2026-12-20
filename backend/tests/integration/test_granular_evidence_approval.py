"""Granular pre-synthesis evidence exclusions, steering notes, and targeted revisions."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import uuid
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.agents.critic import critique
from app.agents.synthesizer import write_report
from app.main import app
from app.orchestration.checkpointing import open_checkpointer
from app.orchestration.coordinator import plan_claimed, run_research
from app.persistence import session as session_module
from app.persistence.models import Evidence, Report
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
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


async def _gated_run(question: str) -> uuid.UUID:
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
        opened = await repo.submit_for_approval(run_id)
        assert opened is not None
    return run_id


def test_source_exclusion_repins_snapshot_steers_synthesizer_and_filters_report() -> None:
    _upgrade()
    asyncio.run(_run(_source_exclusion_and_steering_scenario()))


async def _source_exclusion_and_steering_scenario() -> None:
    run_id = await _gated_run("How does WAL replay preserve committed rows?")
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        all_sources = await repo.list_sources(run_id)
        all_evidence = await repo.list_evidence(run_id)
        pending = (await repo.list_approvals(run_id))[0]
        pre_hash = pending.evidence_snapshot_hash
        assert pre_hash is not None
        assert len(all_sources) >= 2
        assert len(all_evidence) >= 2

    excluded_source = all_sources[0]
    excluded_source_id = str(excluded_source.id)
    cascaded_evidence_ids = sorted(
        str(item.id) for item in all_evidence if item.source_id == excluded_source.id
    )
    assert cascaded_evidence_ids
    expected_included_source_ids = {
        str(item.id) for item in all_sources if item.id != excluded_source.id
    }
    expected_included_evidence_ids = {
        str(item.id) for item in all_evidence if item.source_id != excluded_source.id
    }
    steering_note = "Prioritize durability guarantees and highlight failure boundaries."

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        # Stale snapshot hash must still fail 409 even when exclusions are supplied.
        stale = await client.post(
            f"/api/runs/{run_id}/approve",
            json={
                "note": steering_note,
                "snapshotHash": "0" * 64,
                "excludedSourceIds": [excluded_source_id],
            },
        )
        assert stale.status_code == 409

        # Unknown source / evidence IDs return 422.
        unknown_src = await client.post(
            f"/api/runs/{run_id}/approve",
            json={
                "note": steering_note,
                "snapshotHash": pre_hash,
                "excludedSourceIds": [str(uuid.uuid4())],
            },
        )
        assert unknown_src.status_code == 422

        unknown_ev = await client.post(
            f"/api/runs/{run_id}/approve",
            json={
                "note": steering_note,
                "snapshotHash": pre_hash,
                "excludedEvidenceIds": [str(uuid.uuid4())],
            },
        )
        assert unknown_ev.status_code == 422

        # Excluding all sources returns 422 and leaves run in WAITING_APPROVAL.
        all_excluded = await client.post(
            f"/api/runs/{run_id}/approve",
            json={
                "note": steering_note,
                "snapshotHash": pre_hash,
                "excludedSourceIds": [str(item.id) for item in all_sources],
            },
        )
        assert all_excluded.status_code == 422

        # Excluding all evidence passages directly returns 422.
        all_ev_excluded = await client.post(
            f"/api/runs/{run_id}/approve",
            json={
                "note": steering_note,
                "snapshotHash": pre_hash,
                "excludedEvidenceIds": [str(item.id) for item in all_evidence],
            },
        )
        assert all_ev_excluded.status_code == 422

        # Excluding one source cascades to its evidence, re-pins snapshot, and succeeds.
        approved_res = await client.post(
            f"/api/runs/{run_id}/approve",
            json={
                "note": steering_note,
                "snapshotHash": pre_hash,
                "excludedSourceIds": [excluded_source_id],
            },
        )
        assert approved_res.status_code == 200
        body = approved_res.json()
        assert body["backendStatus"] == "SYNTHESIZING"
        assert body["approval"]["status"] == "approved"
        assert body["approval"]["note"] == steering_note
        assert body["approval"]["excludedSourceIds"] == [excluded_source_id]
        assert body["approval"]["excludedEvidenceIds"] == cascaded_evidence_ids
        effective_hash = body["approval"]["snapshotHash"]
        assert effective_hash != pre_hash
        assert set(body["approval"]["collected"]) == {"findings", "sources", "evidence", "critic"}

        # Reconnect parity: fresh GET /api/runs/{run_id} returns identical approval state.
        reloaded = (await client.get(f"/api/runs/{run_id}")).json()
        assert reloaded["approval"]["snapshotHash"] == effective_hash
        assert reloaded["approval"]["excludedSourceIds"] == [excluded_source_id]
        assert reloaded["approval"]["excludedEvidenceIds"] == cascaded_evidence_ids
        assert reloaded["approval"]["note"] == steering_note

    async with maker() as session:
        repo = ResearchRepository(session)
        stored_approval = await repo.get_approved_approval(run_id)
        assert stored_approval is not None
        assert stored_approval.evidence_snapshot_hash == effective_hash
        assert set(stored_approval.snapshot_source_ids or []) == expected_included_source_ids
        assert set(stored_approval.snapshot_evidence_ids or []) == expected_included_evidence_ids
        assert stored_approval.decision_payload_json == {
            "preDecisionSnapshotHash": pre_hash,
            "effectiveSnapshotHash": effective_hash,
            "excludedSourceIds": [excluded_source_id],
            "excludedEvidenceIds": cascaded_evidence_ids,
            "synthesisInstruction": steering_note,
        }

        # Spy provider confirms synthesizer receives ONLY included sources/evidence + reviewer instruction.
        captured_messages: list[list[dict[str, str]]] = []
        included_id = sorted(expected_included_source_ids)[0]

        class _SpyProvider:
            def complete_structured(
                self, schema: object, messages: list[dict[str, str]], *, fault: str | None = None
            ) -> dict[str, object]:
                del schema, fault
                captured_messages.append(list(messages))
                cite = "{{" + included_id + "}}"
                return {
                    "title": "WAL Durability Synthesis",
                    "summary": f"Committed rows survive crash recovery via WAL replay {cite}.",
                    "sections": [
                        {
                            "id": "findings",
                            "heading": "Findings",
                            "content": f"WAL replay preserves committed writes across restarts {cite}.",
                        }
                    ],
                    "limitations": ["This run was simulated."],
                }

        assert await write_report(session, run_id, provider=_SpyProvider()) is True
        assert len(captured_messages) == 1
        user_prompt = captured_messages[0][1]["content"]
        assert steering_note in user_prompt
        assert "Reviewer synthesis guidance" in user_prompt
        assert excluded_source_id not in user_prompt
        for sid in expected_included_source_ids:
            assert sid in user_prompt

        completed = await repo.get_run(run_id)
        assert completed.status == "COMPLETED"
        assert completed.final_report_id is not None
        report = await session.get(Report, completed.final_report_id)
        assert report is not None
        assert excluded_source_id not in report.citation_map
        assert set(report.citation_map.keys()) == expected_included_source_ids

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        presented = (await client.get(f"/api/runs/{run_id}/report")).json()
        presented_ids = {item["id"] for item in presented["sources"]}
        assert excluded_source_id not in presented_ids
        assert presented_ids == expected_included_source_ids


def test_evidence_exclusion_and_post_exclusion_drift_detection() -> None:
    _upgrade()
    asyncio.run(_run(_evidence_exclusion_and_drift_scenario()))


async def _evidence_exclusion_and_drift_scenario() -> None:
    # 1. Exclude a single evidence passage and confirm demo synthesis omits it cleanly.
    run_id = await _gated_run("Verify single passage exclusion during demo synthesis.")
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        all_evidence = await repo.list_evidence(run_id)
        pending = (await repo.list_approvals(run_id))[0]
        pre_hash = pending.evidence_snapshot_hash
        assert pre_hash is not None
        assert len(all_evidence) >= 2

    dropped_ev = all_evidence[0]
    dropped_ev_id = str(dropped_ev.id)
    kept_ev_ids = {str(item.id) for item in all_evidence if item.id != dropped_ev.id}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        res = await client.post(
            f"/api/runs/{run_id}/approve",
            json={
                "note": "Keep focus on remaining passages.",
                "snapshotHash": pre_hash,
                "excludedEvidenceIds": [dropped_ev_id],
            },
        )
        assert res.status_code == 200
        assert res.json()["approval"]["excludedSourceIds"] == []
        assert res.json()["approval"]["excludedEvidenceIds"] == [dropped_ev_id]

    async with maker() as session:
        repo = ResearchRepository(session)
        approved = await repo.get_approved_approval(run_id)
        assert approved is not None
        assert set(approved.snapshot_evidence_ids or []) == kept_ev_ids
        assert await write_report(session, run_id) is True
        completed = await repo.get_run(run_id)
        assert completed.status == "COMPLETED"
        report = await session.get(Report, completed.final_report_id)
        assert report is not None
        assert "Keep focus on remaining passages." in report.markdown

    # 2. Mutating an INCLUDED row after exclusion re-pinning still triggers snapshot mismatch failure.
    drift_run = await _gated_run("Verify drift detection remains active after exclusions.")
    async with maker() as session:
        repo = ResearchRepository(session)
        sources = await repo.list_sources(drift_run)
        evidence = await repo.list_evidence(drift_run)
        pending = (await repo.list_approvals(drift_run))[0]
        assert len(sources) >= 2
        excluded_src_id = str(sources[0].id)
        kept_ev = next(item for item in evidence if str(item.source_id) != excluded_src_id)
        kept_ev_id = kept_ev.id
        pending_hash = pending.evidence_snapshot_hash
        if session.in_transaction():
            await session.commit()
        await repo.approve_run(
            drift_run,
            "approved subset",
            expected_snapshot_hash=pending_hash,
            excluded_source_ids=[excluded_src_id],
        )
        if session.in_transaction():
            await session.commit()
        async with session.begin():
            row = await session.get(Evidence, kept_ev_id)
            assert row is not None
            row.passage = "tampered included passage after re-pinning"
        assert await write_report(session, drift_run) is False
        failed = await repo.get_run(drift_run)
        assert failed.status == "FAILED"
        assert "evidence snapshot mismatch" in (failed.error_summary or "")
        count = await session.scalar(
            select(func.count()).select_from(Report).where(Report.run_id == drift_run)
        )
        assert int(count or 0) == 0


def test_targeted_per_task_revisions_and_snapshot_verification() -> None:
    _upgrade()
    asyncio.run(_run(_targeted_revision_scenario()))


async def _targeted_revision_scenario() -> None:
    run_id = await _gated_run("Targeted per-task revision with snapshot verification.")
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        tasks = await repo.list_tasks(run_id)
        research_tasks = [task for task in tasks if task.task_type == "research"]
        assert len(research_tasks) >= 3
        first_approval = (await repo.list_approvals(run_id))[0]
        first_hash = first_approval.evidence_snapshot_hash
        assert first_hash is not None

    targets = [research_tasks[1].id, research_tasks[2].id]
    revision_note = "Gather primary benchmarks for tasks 2 and 3."

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        # Stale snapshot hash on /revise returns 409.
        stale = await client.post(
            f"/api/runs/{run_id}/revise",
            json={
                "note": revision_note,
                "snapshotHash": "0" * 64,
                "targetTaskIds": targets,
            },
        )
        assert stale.status_code == 409

        # Invalid targets (non-research, unknown, or >3) return 422.
        for bad_targets in (
            ["critic"],
            ["synthesis"],
            ["does-not-exist"],
            [""],
            ["research-1", "research-2", "research-3", "research-4"],
        ):
            bad = await client.post(
                f"/api/runs/{run_id}/revise",
                json={
                    "note": revision_note,
                    "snapshotHash": first_hash,
                    "targetTaskIds": bad_targets,
                },
            )
            assert bad.status_code == 422

        # Valid targeted revision transitions to RUNNING and creates one revision task per target.
        revised = await client.post(
            f"/api/runs/{run_id}/revise",
            json={
                "note": revision_note,
                "snapshotHash": first_hash,
                "targetTaskIds": targets,
            },
        )
        assert revised.status_code == 200
        revised_body = revised.json()
        assert revised_body["backendStatus"] == "RUNNING"
        assert revised_body["approval"]["status"] == "revised"
        assert revised_body["approval"]["targetTaskIds"] == targets

        graph = (await client.get(f"/api/runs/{run_id}/graph")).json()
        edge_pairs = {(edge["source"], edge["target"]) for edge in graph["edges"]}
        for target_id in targets:
            rev_id = f"{target_id}-revision"
            assert (target_id, rev_id) in edge_pairs
            assert (rev_id, "critic") in edge_pairs

    async with maker() as session:
        repo = ResearchRepository(session)
        tasks_after = {task.id: task for task in await repo.list_tasks(run_id)}
        for target_id in targets:
            rev_id = f"{target_id}-revision"
            assert rev_id in tasks_after
            rev_task = tasks_after[rev_id]
            assert rev_task.status == "ready"
            assert rev_task.dependencies == [target_id]
            assert rev_task.question == revision_note
            assert rev_task.title == f"Revise: {tasks_after[target_id].title}"
        assert tasks_after["critic"].status == "queued"
        assert tasks_after["critic"].output_json is None
        approvals = await repo.list_approvals(run_id)
        assert approvals[0].decision_payload_json == {
            "preDecisionSnapshotHash": first_hash,
            "targetTaskIds": targets,
            "createdTaskIds": [f"{tid}-revision" for tid in targets],
            "note": revision_note,
        }

    # Drive worker ticks through both targeted revision tasks + critic -> second WAITING_APPROVAL.
    async with open_checkpointer() as saver:
        graph_runner = build_graph_runner(saver)
        for _ in range(10):
            await _drive(saver, graph_runner, str(run_id))
            async with maker() as session:
                status = (await ResearchRepository(session).get_run(run_id)).status
            if status == "WAITING_APPROVAL":
                break

    async with maker() as session:
        repo = ResearchRepository(session)
        run_after = await repo.get_run(run_id)
        assert run_after.status == "WAITING_APPROVAL"
        approvals = await repo.list_approvals(run_id)
        assert len(approvals) == 2
        second_hash = approvals[1].evidence_snapshot_hash
        assert second_hash is not None
        assert second_hash != first_hash

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        approved = await client.post(
            f"/api/runs/{run_id}/approve",
            json={"note": "Approved after targeted revision", "snapshotHash": second_hash},
        )
        assert approved.status_code == 200
        assert approved.json()["backendStatus"] == "SYNTHESIZING"

    async with maker() as session:
        assert await write_report(session, run_id) is True
        completed = await ResearchRepository(session).get_run(run_id)
        assert completed.status == "COMPLETED"
        assert completed.final_report_id is not None

    # Backwards-compatible default revision when targetTaskIds and snapshotHash are omitted.
    default_run = await _gated_run("Default revision remains backwards-compatible.")
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        default_res = await client.post(
            f"/api/runs/{default_run}/revise",
            json={"note": "Fetch primary specification details."},
        )
        assert default_res.status_code == 200
        default_body = default_res.json()
        assert default_body["backendStatus"] == "RUNNING"
        assert default_body["approval"]["status"] == "revised"
        assert default_body["approval"]["targetTaskIds"] == []

    async with maker() as session:
        repo = ResearchRepository(session)
        tasks_default = {task.id: task for task in await repo.list_tasks(default_run)}
        assert "research-1-revision" in tasks_default
        assert tasks_default["research-1-revision"].title == "Revision requested"
        assert tasks_default["research-1-revision"].dependencies == ["research-1"]
        assert "research-1-revision" in tasks_default["critic"].dependencies


def build_graph_runner(saver):
    from app.orchestration.graph import build_graph

    return build_graph(saver)
