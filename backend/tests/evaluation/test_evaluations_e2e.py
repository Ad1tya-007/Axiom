"""End-to-end tests for real user run scoring, scopes, cost estimates, and UI runner options."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.evaluation.cost import (
    capture_usage,
    estimate_cost_usd,
    estimate_run_tokens_and_cost,
    format_cost_usd,
    record_llm_usage,
)
from app.evaluation.runner import USER_SUITE_VERSION, is_explicitly_simulated, is_simulated_run
from app.main import app
from app.persistence import session as session_module
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_cost_estimation_and_usage_capture() -> None:
    assert format_cost_usd(Decimal("0")) == "$0.00"
    assert format_cost_usd(Decimal("0.00001")) == "<$0.0001"
    assert format_cost_usd(Decimal("0.0042")) == "$0.0042"
    assert format_cost_usd(Decimal("1.234")) == "$1.23"

    mini_cost = estimate_cost_usd("gpt-4o-mini", 1000, 500)
    full_cost = estimate_cost_usd("gpt-4.1", 1000, 500)
    assert full_cost > mini_cost > Decimal("0")

    with capture_usage() as usage:
        record_llm_usage("gpt-4o-mini", 1000, 500)
        record_llm_usage("gpt-4o-mini", 2000, 1000)
    assert usage.prompt_tokens == 3000
    assert usage.completion_tokens == 1500
    assert usage.total_tokens == 4500
    assert usage.cost_usd == estimate_cost_usd("gpt-4o-mini", 3000, 1500)

    class _Run:
        question = "How does PostgreSQL WAL recovery work?"
        token_count = None
        cost_estimate = None
        llm_model = "gpt-4o-mini"
        configuration = {"depth": "standard"}

    class _Task:
        task_type = "research"
        question = "Describe PostgreSQL write-ahead log replay."
        output_json = {"summary": "done"}

    class _Evidence:
        claim = "WAL replays committed records"
        passage = "PostgreSQL writes changes to the write-ahead log before data pages."

    class _Report:
        markdown = "# Report\n\nPostgreSQL replays committed WAL records after crash recovery."

    sim_tokens, sim_cost = estimate_run_tokens_and_cost(
        _Run(), [_Task()], [_Evidence()], _Report(), simulated=True
    )
    assert sim_tokens == 0
    assert sim_cost == Decimal("0")

    live_tokens, live_cost = estimate_run_tokens_and_cost(
        _Run(), [_Task()], [_Evidence()], _Report(), simulated=False
    )
    assert live_tokens > 0
    assert live_cost > Decimal("0")


def test_simulated_flag_helpers() -> None:
    assert not is_explicitly_simulated({"depth": "survey"})
    assert is_explicitly_simulated({"evaluation": {"harness": True, "simulated": True}})
    assert not is_explicitly_simulated({"evaluation": {"harness": True, "simulated": False}})
    assert is_simulated_run({"evaluation": {"simulated": True}}, server_demo_mode=False)
    assert not is_simulated_run({"evaluation": {"simulated": False}}, server_demo_mode=False)
    assert is_simulated_run({"evaluation": {"simulated": False}}, server_demo_mode=True)


def test_user_runs_and_benchmark_scopes_end_to_end() -> None:
    _upgrade()
    session_module._shared = None
    asyncio.run(_e2e_body())


async def _e2e_body() -> None:
    try:
        await _run_scenarios()
    finally:
        await _close_pool()


async def _run_scenarios() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        # 1. Start a normal user research run and drive it through approval to COMPLETED.
        created = await client.post(
            "/api/runs",
            json={
                "question": "How does WAL replay work after a database crash?",
                "config": {
                    "depth": "survey",
                    "sources": "mixed",
                    "budget": "standard",
                    "model": "gpt-4o-mini",
                },
            },
        )
        assert created.status_code == 201, created.text
        user_run_id = created.json()["id"]

        status = await _drive_worker_until(
            client, user_run_id, {"WAITING_APPROVAL", "COMPLETED", "FAILED"}
        )
        assert status == "WAITING_APPROVAL"

        approved = await client.post(f"/api/runs/{user_run_id}/approve", json={"note": "Looks good"})
        assert approved.status_code == 200, approved.text

        status = await _drive_worker_until(client, user_run_id, {"COMPLETED", "FAILED"})
        assert status == "COMPLETED"

        # 2. Verify scope=runs and scope=all score and surface the real user run.
        runs_scope = await client.get("/api/evaluations/results", params={"scope": "runs"})
        assert runs_scope.status_code == 200
        runs_body = runs_scope.json()
        assert runs_body["scope"] == "runs"
        assert runs_body["historyKind"] == "runs"
        assert runs_body["counts"]["userRunsScored"] >= 1
        user_metrics = {m["id"]: m for m in runs_body["metrics"]}
        assert user_metrics["completion"]["numerator"] >= 1
        assert user_metrics["completion"]["denominator"] >= 1
        assert user_metrics["precision"]["denominator"] >= 1
        assert user_metrics["coverage"]["denominator"] >= 1
        assert user_metrics["cost"]["displayValue"] == "$0.00"
        assert any(row["runId"] == user_run_id for row in runs_body["userRuns"])
        matched_user = next(row for row in runs_body["userRuns"] if row["runId"] == user_run_id)
        assert matched_user["completion"] == "yes"
        assert matched_user["status"] in {"passed", "partial"}
        assert matched_user["citation"] is not None
        assert matched_user["coverage"] is not None
        assert matched_user["hasReport"] is True

        all_scope = await client.get("/api/evaluations/results", params={"scope": "all"})
        assert all_scope.status_code == 200
        all_body = all_scope.json()
        assert all_body["scope"] == "all"
        all_metrics = {m["id"]: m for m in all_body["metrics"]}
        assert all_metrics["completion"]["denominator"] >= 1
        assert any(row["runId"] == user_run_id for row in all_body["userRuns"])

        # 3. Verify live mode rejection when server is in demo mode.
        bad_live = await client.post(
            "/api/evaluations/run",
            json={"questionIds": ["b01"], "autoApprove": True, "mode": "live"},
        )
        assert bad_live.status_code == 422

        # 4. Trigger a benchmark with model + mode=demo + fault=timeout, verify activeRuns & completion.
        started = await client.post(
            "/api/evaluations/run",
            json={
                "questionIds": ["b01"],
                "autoApprove": True,
                "fault": "timeout",
                "model": "gpt-4.1-mini",
                "mode": "demo",
            },
        )
        assert started.status_code == 202, started.text
        start_payload = started.json()
        assert start_payload["mode"] == "demo"
        assert start_payload["model"] == "gpt-4.1-mini"
        assert start_payload["suiteExecution"]
        bench_run_id = start_payload["runIds"]["b01"]

        while_active = await client.get("/api/evaluations/results", params={"scope": "all"})
        assert while_active.status_code == 200
        active_body = while_active.json()
        assert any(item["runId"] == bench_run_id for item in active_body["activeRuns"])
        b01_active = next(row for row in active_body["benchmarks"] if row["id"] == "b01")
        assert b01_active["activeRunId"] == bench_run_id

        bench_status = await _drive_worker_until(
            client, bench_run_id, {"COMPLETED", "FAILED", "CANCELLED"}
        )
        assert bench_status == "COMPLETED"

        after_bench = await client.get("/api/evaluations/results", params={"scope": "benchmarks"})
        assert after_bench.status_code == 200
        after_body = after_bench.json()
        assert not any(item["runId"] == bench_run_id for item in after_body["activeRuns"])
        b01_done = next(row for row in after_body["benchmarks"] if row["id"] == "b01")
        assert b01_done["activeRunId"] is None
        assert b01_done["latestRunId"] == bench_run_id
        assert b01_done["status"] in {"passed", "partial", "failed"}
        assert b01_done["recovery"] == "Timeout"
        assert b01_done["model"] == "gpt-4.1-mini"
        assert b01_done["simulated"] is True
        assert any(bar["label"] == "Timeout" and bar["recovered"] >= 1 for bar in after_body["recovery"])

        # 5. Export includes user-run-1 records when scope=runs.
        exported = await client.get("/api/evaluations/export", params={"scope": "runs"})
        assert exported.status_code == 200
        assert USER_SUITE_VERSION in exported.text
        assert user_run_id in exported.text


async def _drive_worker_until(
    client: AsyncClient,
    run_id: str,
    target_statuses: set[str],
) -> str:
    env = os.environ.copy()
    env["AXIOM_RUN_ID"] = run_id
    env["AXIOM_DEMO_MODE"] = "true"
    worker = subprocess.Popen(
        [sys.executable, "-m", "app.worker"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    status = ""
    try:
        for _ in range(240):
            current = await client.get(f"/api/runs/{run_id}")
            status = current.json()["backendStatus"]
            if status in target_statuses:
                break
            await asyncio.sleep(0.25)
    finally:
        if worker.poll() is None:
            worker.terminate()
            try:
                worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.kill()
    return status
