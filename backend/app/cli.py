"""Developer commands. This is not a product UI."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from sqlalchemy import text

from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker

_WINDOW = (
    "A tool can run twice if the process dies after the tool returns and before "
    "the commit transaction finishes. The idempotency key collapses the stored "
    "result to one row. External search or fetch can still have happened twice. "
    "The calculator has no external side effect. A repeated external call is "
    "expected for tool-return."
)
_TERMINAL = {"WAITING_APPROVAL", "COMPLETED", "FAILED", "CANCELLED"}
_BACKEND = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    crash = commands.add_parser(
        "crash-test",
        help="Kill a worker after checkpoint or tool-return, then restart it.",
        description=(
            "Modes: checkpoint, tool-return. "
            "A repeated external call is expected for tool-return."
        ),
        epilog=_WINDOW,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    crash.add_argument("--run-id", required=True)
    crash.add_argument("--after", required=True, choices=["checkpoint", "tool-return"])
    traces = commands.add_parser("traces", help="Print spans for one run in timestamp order.")
    traces.add_argument("--run-id", required=True)
    commands.add_parser(
        "seed-admin",
        help="Idempotently seed the admin account from ADMIN_SEED_EMAIL and ADMIN_SEED_PASSWORD.",
    )
    args = parser.parse_args(argv)
    if args.command == "crash-test":
        return asyncio.run(_crash_test(args.run_id, args.after))
    if args.command == "traces":
        return _traces(args.run_id)
    if args.command == "seed-admin":
        return asyncio.run(_seed_admin())
    return 2


async def _seed_admin() -> int:
    from app.auth.seed import ensure_seeded_admin

    status = await ensure_seeded_admin(get_sessionmaker())
    if status == "skipped":
        print(
            "ADMIN_SEED_EMAIL and ADMIN_SEED_PASSWORD must both be set.",
            file=sys.stderr,
        )
        return 1
    print(f"admin_seed={status}")
    return 0


def _traces(run_id: str) -> int:
    from app.observability.tracing import read_spans

    rows = read_spans(run_id)
    if not rows:
        print(f"no spans for {run_id}", file=sys.stderr)
        return 1
    for row in rows:
        error = row.get("error_class")
        shown = error if error else "-"
        print(
            f"{row.get('name')} duration_ms={row.get('duration_ms')} "
            f"status={row.get('status')} error_class={shown}"
        )
    return 0


async def _crash_test(run_id: str, after: str) -> int:
    try:
        parsed = uuid.UUID(run_id)
    except ValueError:
        print("run-id must be a UUID", file=sys.stderr)
        return 2
    if after == "checkpoint":
        return await _checkpoint(parsed)
    return await _tool_return(parsed)


async def _checkpoint(run_id: uuid.UUID) -> int:
    worker = _spawn({"AXIOM_RUN_ID": str(run_id)})
    try:
        if not await _wait(lambda: _checkpoint_ready(run_id), 90):
            print("timed out waiting for a completed task and a checkpoint", file=sys.stderr)
            return 1
        before = await _completed(run_id)
        if not before:
            print("no completed research task", file=sys.stderr)
            return 1
    finally:
        _stop(worker)
    restarted = _spawn({"AXIOM_RUN_ID": str(run_id)})
    try:
        if not await _wait(lambda: _status_in(run_id, _TERMINAL), 180):
            status = await _status_of(run_id)
            print(f"timed out waiting for a terminal status ({status})", file=sys.stderr)
            return 1
        after = await _completed(run_id)
    finally:
        _stop(restarted)
    for task_id, snapshot in before.items():
        if task_id not in after or after[task_id] != snapshot:
            print(f"completed task {task_id} was rerun", file=sys.stderr)
            return 1
    print("checkpoint=ok")
    return 0


async def _tool_return(run_id: uuid.UUID) -> int:
    pause = Path(f"/tmp/axiom-crash-pause-{run_id}")
    log = Path(f"/tmp/axiom-external-calls-{run_id}")
    pause.unlink(missing_ok=True)
    log.write_text("", encoding="utf-8")
    env = {
        "AXIOM_RUN_ID": str(run_id),
        "AXIOM_CRASH_AT": "tool-return",
        "AXIOM_CRASH_PAUSE_FILE": str(pause),
        "AXIOM_EXTERNAL_CALL_LOG": str(log),
    }
    worker = _spawn(env)
    try:
        if not await _wait(lambda: pause.exists(), 90):
            print("timed out waiting for the tool-return pause", file=sys.stderr)
            return 1
        name, key = pause.read_text(encoding="utf-8").splitlines()[:2]
    finally:
        _stop(worker)
    pause.unlink(missing_ok=True)
    restarted = _spawn({"AXIOM_RUN_ID": str(run_id), "AXIOM_EXTERNAL_CALL_LOG": str(log)})
    try:
        if not await _wait(lambda: _tool_committed(run_id, key), 90):
            print("timed out waiting for the restarted tool commit", file=sys.stderr)
            return 1
    finally:
        _stop(restarted)
    calls = [
        line
        for line in log.read_text(encoding="utf-8").splitlines()
        if line.split("\t")[-1:] == [key]
    ]
    stored = await _stored_rows(run_id, key)
    evidence = await _evidence_rows(run_id, key)
    print(f"external_calls={len(calls)}")
    print(f"stored_rows={stored}")
    if len(calls) != 2 or stored != 1 or evidence != 1:
        return 1
    return 0


def _spawn(extra: dict[str, str]) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env.update(extra)
    return subprocess.Popen(
        [sys.executable, "-m", "app.worker"],
        cwd=_BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


async def _wait(ready, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = ready()
            if asyncio.iscoroutine(result):
                result = await result
            if result:
                return True
        except Exception:
            pass
        await asyncio.sleep(0.2)
    return False


async def _checkpoint_ready(run_id: uuid.UUID) -> bool:
    completed = await _completed(run_id)
    if not completed:
        return False
    maker = get_sessionmaker()
    async with maker() as session:
        try:
            row = await session.execute(
                text("SELECT checkpoint_id FROM checkpoints WHERE thread_id = :tid LIMIT 1"),
                {"tid": str(run_id)},
            )
            return row.first() is not None
        except Exception:
            await session.rollback()
            return False


async def _completed(run_id: uuid.UUID) -> dict[str, tuple[int, str]]:
    maker = get_sessionmaker()
    async with maker() as session:
        tasks = await ResearchRepository(session).list_tasks(run_id)
    return {
        task.id: (task.attempt_count, json.dumps(task.output_json, sort_keys=True))
        for task in tasks
        if task.task_type == "research" and task.status == "completed"
    }


async def _status_in(run_id: uuid.UUID, statuses: set[str]) -> bool:
    return await _status_of(run_id) in statuses


async def _status_of(run_id: uuid.UUID) -> str:
    try:
        maker = get_sessionmaker()
        async with maker() as session:
            run = await ResearchRepository(session).get_run(run_id)
        return run.status
    except Exception as exc:
        return type(exc).__name__
    maker = get_sessionmaker()
    async with maker() as session:
        run = await ResearchRepository(session).get_run(run_id)
    return run.status in statuses


async def _tool_committed(run_id: uuid.UUID, key: str) -> bool:
    maker = get_sessionmaker()
    async with maker() as session:
        row = await session.execute(
            text(
                "SELECT status, task_id FROM tool_calls WHERE run_id = :run_id AND idempotency_key = :key"
            ),
            {"run_id": run_id, "key": key},
        )
        found = row.first()
        if found is None or found.status != "committed":
            return False
        evidence = await session.execute(
            text("SELECT count(*) FROM evidence WHERE run_id = :run_id AND task_id = :task_id"),
            {"run_id": run_id, "task_id": found.task_id},
        )
        return int(evidence.scalar_one()) >= 1


async def _stored_rows(run_id: uuid.UUID, key: str) -> int:
    maker = get_sessionmaker()
    async with maker() as session:
        row = await session.execute(
            text(
                "SELECT count(*) FROM tool_calls WHERE run_id = :run_id AND idempotency_key = :key"
            ),
            {"run_id": run_id, "key": key},
        )
        return int(row.scalar_one())


async def _evidence_rows(run_id: uuid.UUID, key: str) -> int:
    maker = get_sessionmaker()
    async with maker() as session:
        task = await session.execute(
            text("SELECT task_id FROM tool_calls WHERE run_id = :run_id AND idempotency_key = :key"),
            {"run_id": run_id, "key": key},
        )
        task_id = task.scalar_one()
        evidence = await session.execute(
            text("SELECT count(*) FROM evidence WHERE run_id = :run_id AND task_id = :task_id"),
            {"run_id": run_id, "task_id": task_id},
        )
        return int(evidence.scalar_one())


if __name__ == "__main__":
    raise SystemExit(main())
