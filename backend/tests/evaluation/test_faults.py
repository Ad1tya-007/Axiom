"""Each injected fault ends in a terminal state. Completed work stays put."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.evaluation.fault_injection import FAULTS, pause_path, recovery_bars
from app.main import app
from app.persistence import session as session_module
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


class _Run:
    def __init__(self, status: str, configuration: dict[str, object]) -> None:
        self.status = status
        self.configuration = configuration


def test_recovery_bars_omit_faults_that_have_not_run() -> None:
    bars = recovery_bars(
        [
            _Run("COMPLETED", {"evaluation": {"harness": True, "fault": "timeout"}}),
            _Run("CREATED", {"evaluation": {"harness": True, "fault": "rate_limit"}}),
            _Run("COMPLETED", {"evaluation": {"harness": True}}),
        ]
    )
    assert bars == [{"label": "Timeout", "recovered": 1, "total": 1}]


def test_each_fault_reaches_a_terminal_status(fault: str) -> None:
    _upgrade()
    session_module._shared = None
    asyncio.run(_fault(fault))


def pytest_generate_tests(metafunc) -> None:
    if "fault" in metafunc.fixturenames:
        metafunc.parametrize("fault", FAULTS)


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _fault(fault: str) -> None:
    try:
        await _body(fault)
    finally:
        if session_module._shared is not None:
            await session_module._shared.kw["bind"].dispose()
            session_module._shared = None


async def _body(fault: str) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        created = await client.post(
            "/api/evaluations/run",
            json={"questionIds": ["b01"], "autoApprove": True, "fault": fault},
        )
        assert created.status_code == 202, created.text
        run_id = created.json()["runIds"]["b01"]
        env = os.environ.copy()
        env["AXIOM_RUN_ID"] = run_id
        env["AXIOM_DEMO_MODE"] = "true"
        worker = _worker(env)
        saved: tuple[str, int] | None = None
        try:
            if fault == "worker_crash":
                deadline = time.time() + 60
                path = Path(pause_path(run_id))
                while time.time() < deadline and not path.exists():
                    if worker.poll() is not None:
                        break
                    await asyncio.sleep(0.1)
                assert path.exists(), _stderr(worker)
                saved = await _completed_snapshot(run_id)
                worker.kill()
                worker.wait(timeout=10)
                worker = _worker(env)
            status = ""
            deadline = time.time() + 180
            while time.time() < deadline:
                if fault == "database_interrupt" and saved is None:
                    saved = await _research_output(run_id)
                current = await client.get(f"/api/runs/{run_id}")
                status = current.json()["backendStatus"]
                if status in _TERMINAL:
                    break
                await asyncio.sleep(0.3)
        finally:
            if worker.poll() is None:
                worker.terminate()
                try:
                    worker.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    worker.kill()
        assert status in _TERMINAL, _stderr(worker)
        if fault == "worker_crash":
            again = await _completed_snapshot(run_id)
            for task_id, payload in (saved or {}).items():
                assert again[task_id] == payload
        if fault == "database_interrupt":
            final = await _research_output(run_id)
            assert final is not None
            assert saved == final
            assert final[1] == 1


def _worker(env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-m", "app.worker"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def _stderr(worker: subprocess.Popen[bytes]) -> str:
    if worker.stderr is None:
        return ""
    return worker.stderr.read().decode()[-2000:]


async def _completed_snapshot(run_id: str) -> dict[str, tuple[str, int]]:
    maker = get_sessionmaker()
    async with maker() as session:
        tasks = await ResearchRepository(session).list_tasks(_uuid(run_id))
    found: dict[str, tuple[str, int]] = {}
    for task in tasks:
        if task.status != "completed" or task.output_json is None:
            continue
        found[task.id] = (json.dumps(task.output_json, sort_keys=True), task.attempt_count)
    return found


async def _research_output(run_id: str) -> tuple[str, int] | None:
    maker = get_sessionmaker()
    async with maker() as session:
        task = await ResearchRepository(session).get_task(_uuid(run_id), "research-1")
    if task is None or task.status != "completed" or task.output_json is None:
        return None
    return json.dumps(task.output_json, sort_keys=True), task.attempt_count


def _uuid(value: str):
    import uuid

    return uuid.UUID(value)
