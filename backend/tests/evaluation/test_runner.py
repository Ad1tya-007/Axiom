"""The suite starts normal research runs and scores them after they finish."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.domain.schemas import parse_run_config
from app.evaluation.dataset import QUESTIONS, SUITE_VERSION
from app.evaluation.runner import auto_approve_enabled, select_questions
from app.main import app
from app.persistence import session as session_module
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


def _drop_pool() -> None:
    session_module._shared = None


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_harness_fields_do_not_change_the_run_config() -> None:
    config = parse_run_config(
        {
            "depth": "survey",
            "sources": "mixed",
            "budget": "standard",
            "evaluation": {"harness": True, "autoApprove": True},
        }
    )
    assert config.depth == "survey"
    assert config.sources == "mixed"
    assert config.budget == "standard"
    assert auto_approve_enabled({"evaluation": {"harness": True, "autoApprove": True}})
    assert not auto_approve_enabled({"evaluation": {"harness": True, "autoApprove": False}})
    assert not auto_approve_enabled({"depth": "survey"})


def test_all_selects_the_twenty_questions() -> None:
    assert [item.id for item in select_questions("all")] == [item.id for item in QUESTIONS]


def test_results_before_and_after_one_question() -> None:
    _upgrade()
    _drop_pool()
    asyncio.run(_one_question())


async def _one_question() -> None:
    try:
        await _one_question_body()
    finally:
        await _close_pool()


async def _one_question_body() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        before = await client.get("/api/evaluations/results")
        assert before.status_code == 200
        body = before.json()
        assert body["history"] == [] or all(point["label"].startswith("S") for point in body["history"])
        assert all(item["total"] > 0 for item in body["recovery"])
        assert "17 / 20" not in before.text
        assert "Six fixture windows" not in before.text

        created = await client.post(
            "/api/evaluations/run",
            json={"questionIds": ["b01"], "autoApprove": True},
        )
        assert created.status_code == 202
        payload = created.json()
        assert payload["suiteVersion"] == SUITE_VERSION
        run_id = payload["runIds"]["b01"]
        detail = await client.get(f"/api/runs/{run_id}")
        assert detail.status_code == 200
        evaluation = detail.json()["config"]["evaluation"]
        assert evaluation["harness"] is True
        assert evaluation["autoApprove"] is True
        assert evaluation["questionId"] == "b01"
        assert evaluation["suiteVersion"] == SUITE_VERSION

        unknown = await client.post(
            "/api/evaluations/run",
            json={"questionIds": ["b99"], "autoApprove": True},
        )
        assert unknown.status_code == 422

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
            for _ in range(360):
                current = await client.get(f"/api/runs/{run_id}")
                status = current.json()["backendStatus"]
                if status in {"COMPLETED", "FAILED", "CANCELLED", "WAITING_APPROVAL"}:
                    break
                await asyncio.sleep(0.5)
        finally:
            if worker.poll() is None:
                worker.terminate()
                try:
                    worker.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    worker.kill()
        stderr = worker.stderr.read().decode() if worker.stderr is not None else ""
        assert status == "COMPLETED", stderr[-2000:]

        results = await client.get("/api/evaluations/results")
        assert results.status_code == 200
        scored = results.json()
        rows = {row["id"]: row for row in scored["benchmarks"]}
        assert rows["b01"]["status"] in {"passed", "partial", "failed"}
        assert rows["b01"]["citation"] is not None
        assert rows["b02"]["status"] == "not_run"
        assert rows["b02"]["notes"] == "Not run"
        assert rows["b02"]["citation"] is None
        assert rows["b01"]["recovery"] == "—"
        assert rows["b02"]["recovery"] == "—"
        completion = next(item for item in scored["metrics"] if item["id"] == "completion")
        assert completion["denominator"] == 1
        cost = next(item for item in scored["metrics"] if item["id"] == "cost")
        assert "token estimate" in cost["hint"]
        assert all(item["total"] > 0 for item in scored["recovery"])
        assert scored["history"]
        assert all(point["label"].startswith("S") for point in scored["history"])
        assert "17 / 20" not in results.text
        assert "Six fixture windows" not in results.text
        assert any("deterministic" in sentence for sentence in scored["methodology"])

        one = await client.get("/api/evaluations/results", params={"questionId": "b01"})
        assert one.status_code == 200
        stored = one.json()
        assert stored
        matched = [row for row in stored if row["runId"] == run_id]
        assert matched
        assert matched[0]["questionId"] == "b01"
        assert matched[0]["rubric"]
        assert matched[0]["judgeOutputs"]["rubricVersion"] == SUITE_VERSION
        assert matched[0]["judgeOutputs"]["model"] == "deterministic"

        exported = await client.get("/api/evaluations/export")
        assert exported.status_code == 200
        assert "application/x-ndjson" in exported.headers["content-type"]
        lines = [json.loads(line) for line in exported.text.splitlines() if line]
        assert any(line["questionId"] == "b01" and line["runId"] == run_id for line in lines)
