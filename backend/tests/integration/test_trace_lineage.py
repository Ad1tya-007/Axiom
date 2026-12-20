"""End-to-end execution traceability, tool telemetry, and audit lineage tests."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.critic import critique
from app.agents.synthesizer import write_report
from app.core.security import AddressBlocked
from app.domain.budgets import Budget, ErrorClass
from app.domain.schemas import RunConfig
from app.main import app
from app.orchestration.coordinator import plan_claimed, run_research
from app.persistence import session as session_module
from app.persistence.models import ResearchRun, ResearchTask
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from app.tools.gateway import ToolError, ToolGateway, events_of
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


def test_tool_gateway_records_telemetry_cache_hits_policy_blocks_and_sanitizes_requests() -> None:
    _upgrade()
    asyncio.run(_run(_tool_telemetry_scenario()))


async def _tool_telemetry_scenario() -> None:
    maker = get_sessionmaker()
    secret_value = "my-" "secret-api-key"
    secret_bearer = "sk-" + "traceSecret12345"
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(
            question="Verify tool call telemetry",
            configuration={
                "depth": "survey",
                "sources": "primary",
                "budget": "standard",
                "blockedDomains": ["blocked.example"],
            },
        )
        run_id = run.id
        await repo.create_task(
            run_id=run_id,
            task_id="research-1",
            task_type="research",
            title="Telemetry task",
            question="How does telemetry work?",
            dependencies=[],
            assigned_worker="researcher",
        )
        async with session.begin():
            stored_run = await session.get(ResearchRun, run_id)
            assert stored_run is not None
            stored_run.status = "RUNNING"
            stored_run.current_phase = "Research"
            task = await session.get(ResearchTask, ("research-1", run_id))
            assert task is not None
            task.status = "running"
            task.attempt_count = 1

        flaky_attempts = {"n": 0}

        def flaky_search(payload):
            flaky_attempts["n"] += 1
            if flaky_attempts["n"] == 1:
                raise TimeoutError(f"upstream timeout Bearer {secret_bearer}")
            return [{"title": "Doc", "url": "https://example.org/doc", "snippet": "ok", "domain": "example.org"}]

        def ssrf_fetch(payload):
            url = payload["url"]
            if "127.0.0.1" in url:
                raise AddressBlocked("resolved address is not allowed")
            return {"title": "OK", "url": url, "text": "hello"}

        budget = Budget.from_config(
            RunConfig(depth="survey", sources="primary", budget="standard"),
            started_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
        )
        gateway = ToolGateway(
            session,
            budget,
            tools={"web_search": flaky_search, "fetch_page": ssrf_fetch},
            sleeper=lambda _s: None,
            blocked_domains=["blocked.example"],
        )

        # 1. Transient failure -> retry -> success (retry_count == 1, latency_ms >= 0)
        first = await gateway.call(
            "web_search",
            {"query": f"wal replay api_key={secret_value}", "max_results": 1},
            run_id=run_id,
            task_id="research-1",
            attempt=1,
        )
        assert len(first) == 1
        assert budget.tool_calls == 1

        # 2. Idempotency replays increment cache_hits without consuming tool budget
        replayed_1 = await gateway.call(
            "web_search",
            {"query": f"wal replay api_key={secret_value}", "max_results": 1},
            run_id=run_id,
            task_id="research-1",
            attempt=1,
        )
        replayed_2 = await gateway.call(
            "web_search",
            {"query": f"wal replay api_key={secret_value}", "max_results": 1},
            run_id=run_id,
            task_id="research-1",
            attempt=1,
        )
        assert replayed_1 == first
        assert replayed_2 == first
        assert budget.tool_calls == 1

        # 3. Domain policy block sets policy_blocked=True and scrubs URL secrets
        with pytest.raises(ToolError) as blocked_domain_exc:
            await gateway.call(
                "fetch_page",
                {"url": f"https://user:pass@blocked.example/secret?api_key={secret_value}"},
                run_id=run_id,
                task_id="research-1",
                attempt=1,
            )
        assert blocked_domain_exc.value.policy_blocked is True

        # 4. SSRF AddressBlocked sets policy_blocked=True
        with pytest.raises(ToolError) as ssrf_exc:
            await gateway.call(
                "fetch_page",
                {"url": "http://127.0.0.1/admin"},
                run_id=run_id,
                task_id="research-1",
                attempt=1,
            )
        assert ssrf_exc.value.policy_blocked is True

        rows = await repo.list_tool_calls(run_id)
        assert len(rows) == 3
        # Deterministic ordering by (created_at, id)
        assert [row.tool_name for row in rows] == ["web_search", "fetch_page", "fetch_page"]
        assert rows == sorted(rows, key=lambda r: (r.created_at, str(r.id)))

        search_row, domain_row, ssrf_row = rows
        assert search_row.status == "committed"
        assert search_row.latency_ms is not None and search_row.latency_ms >= 0
        assert search_row.retry_count == 1
        assert search_row.cache_hits == 2
        assert search_row.policy_blocked is False
        assert "query" in search_row.request_json
        assert secret_value not in json.dumps(search_row.request_json)

        assert domain_row.policy_blocked is True
        assert domain_row.error_class == ErrorClass.PERMANENT.value
        assert domain_row.error_message and "blocked.example" in domain_row.error_message
        assert secret_value not in json.dumps(domain_row.request_json)
        assert "user:pass" not in json.dumps(domain_row.request_json)

        assert ssrf_row.policy_blocked is True
        assert ssrf_row.error_class == ErrorClass.PERMANENT.value
        assert ssrf_row.error_message and "not allowed" in ssrf_row.error_message

        replayed_events = await events_of(session, run_id, "tool.replayed")
        assert len(replayed_events) == 2
        assert replayed_events[-1].payload["cache_hit"] is True
        assert replayed_events[-1].payload["cache_hits"] == 2
        assert secret_value not in json.dumps(replayed_events[-1].payload)


def test_full_trace_lineage_download_graph_and_report_provenance() -> None:
    _upgrade()
    asyncio.run(_run(_full_lineage_scenario()))


async def _full_lineage_scenario() -> None:
    maker = get_sessionmaker()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="user")
        # 404 on unknown run IDs
        missing_id = str(uuid.uuid4())
        assert (await client.get(f"/api/runs/{missing_id}/trace")).status_code == 404
        assert (await client.get(f"/api/runs/{missing_id}/trace/download")).status_code == 404

        created = await client.post(
            "/api/runs",
            json={
                "question": "How does Postgres WAL replay guarantee durability after crashes?",
                "config": {
                    "depth": "survey",
                    "sources": "primary",
                    "budget": "standard",
                    "requirePlanApproval": True,
                    "blockedDomains": ["medium.com"],
                },
            },
        )
        assert created.status_code == 201
        run_id = uuid.UUID(created.json()["id"])

        # Step 1: Plan #1 -> WAITING_PLAN_APPROVAL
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

        waiting_plan = (await client.get(f"/api/runs/{run_id}")).json()
        assert waiting_plan["backendStatus"] == "WAITING_PLAN_APPROVAL"
        plan_hash_1 = waiting_plan["approval"]["planSnapshotHash"]

        # Step 2: Re-plan once with human feedback
        replan_res = await client.post(
            f"/api/runs/{run_id}/plan/replan",
            json={"note": "Focus on crash recovery checkpoints.", "planSnapshotHash": plan_hash_1},
        )
        assert replan_res.status_code == 200
        assert replan_res.json()["backendStatus"] == "PLANNING"

        # Step 3: Plan #2 -> WAITING_PLAN_APPROVAL
        async with maker() as session:
            repo = ResearchRepository(session)
            re_run = await repo.get_run(run_id)
            re_version = re_run.version
            re_question = re_run.question
            re_config = dict(re_run.configuration)
            if session.in_transaction():
                await session.commit()
            await plan_claimed(
                session,
                run_id,
                re_version,
                re_question,
                re_config,
            )

        waiting_plan_2 = (await client.get(f"/api/runs/{run_id}")).json()
        plan_hash_2 = waiting_plan_2["approval"]["planSnapshotHash"]
        proposed_research = [
            t for t in waiting_plan_2["approval"]["tasks"] if t["taskType"] == "research"
        ]
        assert len(proposed_research) >= 2

        # Step 4: Approve plan with human edit (modify first task, drop last, add custom task)
        edited_tasks = [
            {
                "id": proposed_research[0]["id"],
                "title": "Edited: WAL checkpoint replay",
                "question": "How does checkpoint replay recover WAL segments?",
            },
            *[
                {
                    "id": t["id"],
                    "title": t["title"],
                    "question": t["question"],
                    "dependencies": t["dependencies"],
                }
                for t in proposed_research[1:-1]
            ],
            {
                "title": "Custom: fsync durability boundaries",
                "question": "What fsync guarantees protect committed WAL records?",
            },
        ]
        approved_plan_res = await client.post(
            f"/api/runs/{run_id}/plan/approve",
            json={
                "note": "Trimmed scope and added fsync focus.",
                "planSnapshotHash": plan_hash_2,
                "tasks": edited_tasks,
                "blockedDomains": ["medium.com", "reddit.com"],
            },
        )
        assert approved_plan_res.status_code == 200
        assert approved_plan_res.json()["backendStatus"] == "RUNNING"

        # Step 5: Execute research + critic -> WAITING_APPROVAL
        async with maker() as session:
            repo = ResearchRepository(session)
            await run_research(session, run_id)
            await critique(session, run_id)
            assert await repo.submit_for_approval(run_id) is not None
            all_sources = await repo.list_sources(run_id)
            assert len(all_sources) >= 2
            excluded_source_id = str(all_sources[0].id)

        waiting_ev = (await client.get(f"/api/runs/{run_id}")).json()
        assert waiting_ev["backendStatus"] == "WAITING_APPROVAL"
        ev_hash = waiting_ev["approval"]["snapshotHash"]

        # Step 6: Approve synthesis excluding 1 source + adding steering note
        steering_note = "Emphasize WAL fsync guarantees and crash boundaries."
        approved_ev_res = await client.post(
            f"/api/runs/{run_id}/approve",
            json={
                "note": steering_note,
                "snapshotHash": ev_hash,
                "excludedSourceIds": [excluded_source_id],
            },
        )
        assert approved_ev_res.status_code == 200
        effective_ev_hash = approved_ev_res.json()["approval"]["snapshotHash"]

        # Step 7: Synthesize report
        async with maker() as session:
            assert await write_report(session, run_id) is True

        # Verify GET /api/runs/{run_id}/trace
        trace_res = await client.get(f"/api/runs/{run_id}/trace")
        assert trace_res.status_code == 200
        trace = trace_res.json()

        assert trace["run"]["id"] == str(run_id)
        assert trace["run"]["backendStatus"] == "COMPLETED"
        assert trace["run"]["hasReport"] is True
        assert trace["run"]["caps"]["toolCallCap"] == 30
        assert trace["run"]["config"]["blockedDomains"] == ["medium.com", "reddit.com"]

        # Plan + human plan diff
        assert trace["plan"]["replanCount"] == 1
        assert trace["plan"]["diff"] is not None
        assert len(trace["plan"]["diff"]["added"]) == 1
        assert len(trace["plan"]["diff"]["removed"]) == 1
        assert len(trace["plan"]["diff"]["modified"]) == 1
        assert trace["plan"]["guardrails"]["blockedDomains"] == ["medium.com", "reddit.com"]

        # Tasks have timing & summary, never raw messages/prompts
        assert len(trace["tasks"]) >= 3
        for task_row in trace["tasks"]:
            assert "messages" not in task_row
            assert task_row["status"] == "completed"

        # Tool calls recorded with structured query/url and telemetry
        assert len(trace["toolCalls"]) >= 2
        assert any(tc["toolName"] == "web_search" and tc["query"] for tc in trace["toolCalls"])
        assert any(tc["toolName"] == "fetch_page" and tc["url"] for tc in trace["toolCalls"])
        for tc in trace["toolCalls"]:
            assert tc["latencyMs"] is not None and tc["latencyMs"] >= 0
            assert "response_json" not in tc

        # Sources & evidence show excluded state accurately
        excluded_trace_sources = [s for s in trace["sources"] if s["excluded"]]
        included_trace_sources = [s for s in trace["sources"] if not s["excluded"]]
        assert [s["id"] for s in excluded_trace_sources] == [excluded_source_id]
        assert len(included_trace_sources) >= 1
        assert any(ev["excluded"] and ev["sourceId"] == excluded_source_id for ev in trace["evidence"])
        assert any(not ev["excluded"] and ev.get("semanticSupport") for ev in trace["evidence"])

        # Full chronological approval audit log (replan -> plan approve -> evidence approve)
        approvals = trace["approvals"]
        assert [(a["gate"], a["status"]) for a in approvals] == [
            ("plan", "revised"),
            ("plan", "approved"),
            ("evidence", "approved"),
        ]
        assert approvals[0]["note"] == "Focus on crash recovery checkpoints."
        assert approvals[1]["planDiff"] == trace["plan"]["diff"]
        assert approvals[2]["effectiveSnapshotHash"] == effective_ev_hash
        assert approvals[2]["preDecisionSnapshotHash"] == ev_hash
        assert approvals[2]["excludedSourceIds"] == [excluded_source_id]
        assert approvals[2]["note"] == steering_note

        # Report citation provenance excludes excluded source & traces back to task + tool calls
        citations = trace["citations"]
        assert len(citations) >= 1
        cited_source_ids = {c["sourceId"] for c in citations}
        assert excluded_source_id not in cited_source_ids
        first_citation = citations[0]
        assert first_citation["index"] == 1
        assert first_citation["source"]["id"] == first_citation["sourceId"]
        assert len(first_citation["evidence"]) >= 1
        assert len(first_citation["tasks"]) >= 1
        assert len(first_citation["toolCalls"]) >= 1
        assert any(tc["toolName"] == "web_search" for tc in first_citation["toolCalls"])

        # Verify GET /api/runs/{run_id}/trace/download
        dl_res = await client.get(f"/api/runs/{run_id}/trace/download")
        assert dl_res.status_code == 200
        assert "application/json" in dl_res.headers["content-type"]
        assert f'filename="axiom-{run_id}-trace.json"' in dl_res.headers["content-disposition"]
        assert dl_res.json() == trace

        # Verify additive GET /api/runs/{run_id}/graph per-node toolCalls
        graph = (await client.get(f"/api/runs/{run_id}/graph")).json()
        supervisor_node = next(n for n in graph["nodes"] if n["id"] == "supervisor")
        assert supervisor_node["toolCalls"] == []
        research_nodes = [n for n in graph["nodes"] if n["kind"] == "research"]
        assert research_nodes
        assert all(len(n["toolCalls"]) >= 1 for n in research_nodes)

        # Verify additive GET /api/runs/{run_id}/report approvalAudit + per-source provenance
        report = (await client.get(f"/api/runs/{run_id}/report")).json()
        assert report["approvalAudit"]["snapshotHash"] == effective_ev_hash
        assert report["approvalAudit"]["preDecisionSnapshotHash"] == ev_hash
        assert report["approvalAudit"]["excludedSourceCount"] == 1
        assert report["approvalAudit"]["note"] == steering_note
        assert report["approvalAudit"]["resolvedAt"] is not None
        assert excluded_source_id not in {s["id"] for s in report["sources"]}
        for src in report["sources"]:
            prov = src["provenance"]
            assert prov["taskId"] is not None
            assert prov["taskTitle"] is not None
            assert prov["fetchStatus"] == "ok"
            assert prov["searchQuery"] is not None
            assert len(prov["evidence"]) >= 1
            assert len(prov["toolCalls"]) >= 1
