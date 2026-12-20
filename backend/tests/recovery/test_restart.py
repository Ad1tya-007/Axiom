"""Restart the worker process and keep completed task output."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from sqlalchemy import text

from app.orchestration.checkpointing import open_checkpointer
from app.orchestration.coordinator import plan_claimed
from app.persistence.repositories import ResearchRepository
from app.persistence.session import create_engine, create_sessionmaker, get_sessionmaker

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}


def _drop_pool() -> None:
    import app.persistence.session as session_module

    session_module._shared = None


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


def test_restart_keeps_completed_work_and_continues() -> None:
    _upgrade()
    _drop_pool()
    asyncio.run(_restart())


def test_api_restart_returns_the_committed_status() -> None:
    _upgrade()
    _drop_pool()
    asyncio.run(_api())


async def _restart() -> None:
    run_id = await _planned("How does replay survive a killed worker?")
    hold = Path(f"/tmp/axiom-hold-{run_id}")
    hold.write_text("hold")
    env = os.environ.copy()
    env["AXIOM_RUN_ID"] = str(run_id)
    env["AXIOM_HOLD_FILE"] = str(hold)
    first = _worker(env)
    second = None
    try:
        done = await _wait_task(run_id, "research-1", {"completed"})
        saved_output = json.dumps(done.output_json, sort_keys=True)
        saved_attempt = done.attempt_count
        before = await _checkpoint_id(run_id)
        first.kill()
        first.wait(timeout=10)
        hold.unlink(missing_ok=True)
        second = _worker(env)
        await _wait_task(run_id, "research-2", {"running", "completed"})
        await _wait_run_status(run_id, {"WAITING_APPROVAL"})
        again = await _wait_task(run_id, "research-1", {"completed"})
        assert json.dumps(again.output_json, sort_keys=True) == saved_output
        assert again.attempt_count == saved_attempt
        stored = await _completed_ids(run_id)
        after = await _wait_checkpoint_sync(run_id, str(before["id"]), stored)
        completed = set(after["completed_ids"])
        assert "research-1" in completed
        assert "research-2" in completed
        assert completed == stored
        tables = await _tables()
        assert any("checkpoint" in name for name in tables)
    finally:
        hold.unlink(missing_ok=True)
        if first.poll() is None:
            first.kill()
        if second is not None and second.poll() is None:
            second.kill()


async def _api() -> None:
    port = "8765"
    env = os.environ.copy()
    api = _api_process(port, env)
    worker = None
    try:
        await _wait_health(port)
        cookie = await _signup_cookie(port)
        run_id = await _post_run(port, cookie)
        env["AXIOM_RUN_ID"] = run_id
        worker = _worker(env)
        await _wait_status(port, run_id, {"RUNNING", "WAITING_APPROVAL", "COMPLETED"}, cookie)
        worker.kill()
        worker.wait(timeout=10)
        worker = None
        status = await _get_status(port, run_id, cookie)
        api.kill()
        api.wait(timeout=10)
        api = _api_process(port, env)
        await _wait_health(port)
        again = await _get_status(port, run_id, cookie)
        assert again == status
    finally:
        if api.poll() is None:
            api.kill()
        if worker is not None and worker.poll() is None:
            worker.kill()


def _worker(env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-m", "app.worker"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _api_process(port: str, env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", port],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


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


async def _wait_task(run_id, task_id: str, statuses: set[str]):
    maker = get_sessionmaker()
    deadline = time.time() + 60
    while time.time() < deadline:
        async with maker() as session:
            task = await ResearchRepository(session).get_task(run_id, task_id)
        if task is not None and task.status in statuses:
            return task
        await asyncio.sleep(0.2)
    raise AssertionError(f"{task_id} never reached {statuses}")


async def _wait_run_status(run_id, statuses: set[str]):
    maker = get_sessionmaker()
    deadline = time.time() + 60
    while time.time() < deadline:
        async with maker() as session:
            run = await ResearchRepository(session).get_run(run_id)
        if run.status in statuses:
            return run
        await asyncio.sleep(0.2)
    raise AssertionError(f"run {run_id} never reached {statuses}")


async def _checkpoint_id(run_id) -> dict[str, object]:
    async with open_checkpointer() as saver:
        tup = await saver.aget_tuple({"configurable": {"thread_id": str(run_id)}})
    assert tup is not None
    values = tup.checkpoint.get("channel_values", {})
    return {"id": tup.checkpoint.get("id"), "completed_ids": list(values.get("completed_ids") or [])}


async def _wait_checkpoint_sync(run_id, previous: str, expected: set[str]) -> dict[str, object]:
    """Wait until the checkpoint advances past ``previous`` and records ``expected`` completed tasks."""

    deadline = time.time() + 60
    last: dict[str, object] | None = None
    while time.time() < deadline:
        last = await _checkpoint_id(run_id)
        if str(last["id"]) != previous and set(last["completed_ids"]) == expected:
            return last
        await asyncio.sleep(0.2)
    raise AssertionError(
        f"checkpoint did not sync from {previous} to {sorted(expected)} (last={last})"
    )


async def _completed_ids(run_id) -> set[str]:
    maker = get_sessionmaker()
    async with maker() as session:
        tasks = await ResearchRepository(session).list_tasks(run_id)
    return {task.id for task in tasks if task.status == "completed"}


async def _tables() -> list[str]:
    engine = create_engine()
    maker = create_sessionmaker(engine)
    try:
        async with maker() as session:
            rows = await session.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            return [str(name) for name in rows.all()]
    finally:
        await engine.dispose()


async def _wait_health(port: str) -> None:
    import urllib.request

    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                if response.status == 200:
                    return
        except Exception:
            await asyncio.sleep(0.2)
    raise AssertionError("api did not start")


async def _signup_cookie(port: str) -> str:
    import json
    import urllib.request
    import uuid

    body = json.dumps(
        {
            "email": f"restart-{uuid.uuid4().hex[:10]}@example.test",
            "password": "correct-horse-battery-staple",
        }
    ).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/auth/signup",
        data=body,
        headers={"content-type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        set_cookie = response.headers.get("Set-Cookie", "")
        return set_cookie.split(";", 1)[0]


async def _post_run(port: str, cookie: str) -> str:
    import json
    import urllib.request

    body = json.dumps({"question": "Restart the API.", "config": _CONFIG}).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/runs",
        data=body,
        headers={"content-type": "application/json", "Cookie": cookie},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)["id"]


async def _get_status(port: str, run_id: str, cookie: str) -> str:
    import json
    import urllib.request

    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/runs/{run_id}",
        headers={"Cookie": cookie},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)["backendStatus"]


async def _wait_status(port: str, run_id: str, statuses: set[str], cookie: str) -> str:
    deadline = time.time() + 60
    while time.time() < deadline:
        try:
            status = await _get_status(port, run_id, cookie)
        except Exception:
            await asyncio.sleep(0.2)
            continue
        if status in statuses:
            return status
        await asyncio.sleep(0.2)
    raise AssertionError(f"status never reached {statuses}")
