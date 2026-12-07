"""A short Postgres outage does not fail a running research run."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

from app.orchestration.coordinator import plan_claimed
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


def test_database_blip_does_not_fail_the_run() -> None:
    _upgrade()
    import app.persistence.session as session_module

    session_module._shared = None
    asyncio.run(_blip())


async def _blip() -> None:
    run_id = await _planned("Keep going when Postgres blinks.")
    env = os.environ.copy()
    env["AXIOM_RUN_ID"] = str(run_id)
    worker = subprocess.Popen(
        [sys.executable, "-m", "app.worker"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        await _wait_status(run_id, {"RUNNING"})
        subprocess.run(["docker", "compose", "stop", "postgres"], cwd=ROOT, check=True)
        time.sleep(2)
        subprocess.run(["docker", "compose", "start", "postgres"], cwd=ROOT, check=True)
        _wait_healthy()
        status = await _wait_status(run_id, {"RUNNING", "WAITING_APPROVAL", "COMPLETED", "SYNTHESIZING"})
        assert status != "FAILED"
    finally:
        if worker.poll() is None:
            worker.kill()
        subprocess.run(["docker", "compose", "start", "postgres"], cwd=ROOT, check=False)
        _wait_healthy()


async def _planned(question: str):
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


async def _wait_status(run_id, statuses: set[str]) -> str:
    maker = get_sessionmaker()
    deadline = time.time() + 60
    while time.time() < deadline:
        try:
            async with maker() as session:
                run = await ResearchRepository(session).get_run(run_id)
            if run.status in statuses:
                return run.status
        except Exception:
            await asyncio.sleep(0.3)
            continue
        await asyncio.sleep(0.2)
    raise AssertionError(f"status never reached {statuses}")


def _wait_healthy() -> None:
    deadline = time.time() + 40
    while time.time() < deadline:
        result = subprocess.run(
            ["docker", "compose", "exec", "-T", "postgres", "pg_isready", "-U", "axiom", "-d", "axiom"],
            cwd=ROOT,
            capture_output=True,
        )
        if result.returncode == 0:
            return
        time.sleep(0.5)
    raise AssertionError("postgres did not become ready")
