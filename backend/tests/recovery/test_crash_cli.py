"""The crash-test command kills a real worker and restarts it."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


def _drop_pool() -> None:
    import app.persistence.session as session_module

    session_module._shared = None


def test_help_names_both_modes_and_the_duplicate_call() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "app.cli", "crash-test", "--help"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    text = proc.stdout
    assert "checkpoint" in text
    assert "tool-return" in text
    assert "repeated external call is expected for tool-return" in text
    assert "calculator has no external side effect" in text


def test_checkpoint_mode_exits_zero() -> None:
    _upgrade()
    _drop_pool()
    run_id = asyncio.run(_created("Checkpoint crash."))
    proc = subprocess.run(
        [sys.executable, "-m", "app.cli", "crash-test", "--run-id", str(run_id), "--after", "checkpoint"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    assert "checkpoint=ok" in proc.stdout


def test_tool_return_mode_runs_the_external_call_twice() -> None:
    _upgrade()
    _drop_pool()
    run_id = asyncio.run(_created("Tool-return crash."))
    proc = subprocess.run(
        [sys.executable, "-m", "app.cli", "crash-test", "--run-id", str(run_id), "--after", "tool-return"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    assert "external_calls=2" in proc.stdout
    assert "stored_rows=1" in proc.stdout


async def _created(question: str):
    maker = get_sessionmaker()
    async with maker() as session:
        run = await ResearchRepository(session).create_run(question=question, configuration=_CONFIG)
        return run.id
