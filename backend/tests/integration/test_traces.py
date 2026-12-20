"""A demo run writes local spans the traces command can print."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.main import app
from app.persistence import session as session_module
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_REQUIRED = ("run.create", "plan.validate", "tool.web_search", "checkpoint.save", "transition", "report.validate")


def test_demo_run_writes_spans_and_keeps_secrets_out_of_them() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)
    session_module._shared = None
    asyncio.run(_body())


async def _body() -> None:
    try:
        await _run()
    finally:
        if session_module._shared is not None:
            await session_module._shared.kw["bind"].dispose()
            session_module._shared = None


async def _run() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        created = await client.post(
            "/api/evaluations/run",
            json={"questionIds": ["b01"], "autoApprove": True},
        )
        assert created.status_code == 202
        run_id = created.json()["runIds"]["b01"]
        env = os.environ.copy()
        env["AXIOM_RUN_ID"] = run_id
        env["AXIOM_DEMO_MODE"] = "true"
        env["LLM_API_KEY"] = "super-" "secret"
        env["SEARCH_API_KEY"] = "super-" "secret"
        worker = subprocess.Popen(
            [sys.executable, "-m", "app.worker"],
            cwd=BACKEND,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            status = ""
            deadline = time.time() + 180
            while time.time() < deadline:
                current = await client.get(f"/api/runs/{run_id}")
                status = current.json()["backendStatus"]
                if status in {"COMPLETED", "FAILED", "CANCELLED"}:
                    break
                await asyncio.sleep(0.3)
            if status == "COMPLETED":
                span_file = BACKEND / "traces" / f"{run_id}.jsonl"
                flush_deadline = time.time() + 5
                while time.time() < flush_deadline:
                    if span_file.exists() and '"checkpoint.save"' in span_file.read_text(
                        encoding="utf-8"
                    ):
                        break
                    await asyncio.sleep(0.1)
        finally:
            if worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=5)
        assert status == "COMPLETED"
        detail = await client.get(f"/api/runs/{run_id}")
        metrics = detail.json()["metrics"]
        assert metrics["promptTokens"] is None
        assert metrics["completionTokens"] is None
        assert metrics["costEstimate"] is None
        assert metrics["costLabel"] == "unavailable"
        assert isinstance(metrics["toolCalls"], int)
        assert isinstance(metrics["iterations"], int)
        assert isinstance(metrics["retries"], int)
        traced = subprocess.run(
            [sys.executable, "-m", "app.cli", "traces", "--run-id", run_id],
            cwd=BACKEND,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        text = traced.stdout
        for name in _REQUIRED:
            assert name in text
        for line in text.splitlines():
            duration = int(line.split("duration_ms=")[1].split()[0])
            assert duration >= 0
        span_file = BACKEND / "traces" / f"{run_id}.jsonl"
        assert span_file.exists()
        stored = span_file.read_text(encoding="utf-8")
        assert ("super-" "secret") not in stored
        assert ("super-" "secret") not in text
