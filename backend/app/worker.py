"""Poll active runs. Startup reloads checkpoints and does not rerun completed tasks."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import uuid

from app.orchestration.checkpointing import open_checkpointer
from app.orchestration.graph import build_graph
from app.observability.tracing import emit
from app.orchestration.recovery import is_database_outage, recover_run
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker

logger = logging.getLogger("axiom.worker")
_POLL_SECONDS = 1
_TICK_FAILURE_CAP = 2
_ACTIVE = ("CREATED", "PLANNING", "RUNNING", "SYNTHESIZING")
_FAILABLE = {"PLANNING", "RUNNING", "SYNTHESIZING"}
_SECRET = re.compile(r"(?i)(?:bearer\s+\S+|sk-[A-Za-z0-9_\-]+)")
_JSON_BLOB = re.compile(r"\{.*\}", re.DOTALL)
_tick_failures: dict[str, tuple[int, int]] = {}


async def serve(only_run_id: str | None = None) -> None:
    delay = 0.5
    while True:
        try:
            async with open_checkpointer() as saver:
                await _recover(only_run_id)
                graph = build_graph(saver)
                delay = 0.5
                while True:
                    try:
                        worked = await _drive(saver, graph, only_run_id)
                    except Exception as exc:
                        if is_database_outage(exc):
                            logger.error("system database unavailable: %s", exc)
                            await asyncio.sleep(delay)
                            delay = min(8.0, delay * 2)
                            break
                        logger.error("worker tick failed: %s", _redacted_tick_reason(exc))
                        worked = False
                    if not worked:
                        await asyncio.sleep(_POLL_SECONDS)
        except Exception as exc:
            if is_database_outage(exc):
                logger.error("system database unavailable: %s", exc)
                await asyncio.sleep(delay)
                delay = min(8.0, delay * 2)
                continue
            logger.exception("worker stopped")
            await asyncio.sleep(delay)
            continue


async def _recover(only_run_id: str | None) -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        if only_run_id:
            run_ids = [uuid.UUID(only_run_id)]
        else:
            run_ids = []
            for status in ("PLANNING", "RUNNING", "SYNTHESIZING"):
                run_ids.extend(run.id for run in await repo.list_by_status(status))
        if session.in_transaction():
            await session.commit()
        for run_id in run_ids:
            run = await repo.get_run(run_id)
            if run.status in {"PAUSED", "WAITING_PLAN_APPROVAL", "WAITING_APPROVAL"}:
                continue
            await recover_run(session, run_id)


async def _drive(saver, graph, only_run_id: str | None) -> bool:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        if only_run_id:
            runs = [await repo.get_run(uuid.UUID(only_run_id))]
        else:
            runs = []
            for status in _ACTIVE:
                runs.extend(await repo.list_by_status(status))
        if session.in_transaction():
            await session.commit()
    worked = False
    for run in runs:
        if run.status not in _ACTIVE:
            continue
        try:
            worked = await _advance_run(saver, graph, run) or worked
        except Exception as exc:
            if is_database_outage(exc):
                raise
            count = _note_tick_failure(run.id, run.version)
            reason = _redacted_tick_reason(exc)
            logger.error("worker tick failed: %s", reason)
            if count >= _TICK_FAILURE_CAP:
                await _stop_run(run.id, f"The worker stopped after a repeated error: {reason}")
                _clear_tick_failure(run.id)
            worked = False
    return worked


def _redacted_tick_reason(exc: BaseException) -> str:
    """Exception class and a short message. No key material and no model document."""

    text = f"{type(exc).__name__}: {exc}"
    text = _SECRET.sub("[redacted]", text)
    text = _JSON_BLOB.sub("[redacted]", text)
    if "input_value" in text or len(text) > 240:
        text = f"{type(exc).__name__}: repeated step failed"
    return text


def _note_tick_failure(run_id: uuid.UUID, version: int) -> int:
    key = str(run_id)
    previous = _tick_failures.get(key)
    count = (previous[1] + 1) if previous is not None and previous[0] == version else 1
    _tick_failures[key] = (version, count)
    return count


def _clear_tick_failure(run_id: uuid.UUID) -> None:
    _tick_failures.pop(str(run_id), None)


async def _stop_run(run_id: uuid.UUID, reason: str) -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.get_run(run_id)
        if session.in_transaction():
            await session.commit()
        if run.status not in _FAILABLE:
            return
        await repo.fail_run(run_id, run.status, run.version, reason[:500])


async def _advance_run(saver, graph, run) -> bool:
    config = {"configurable": {"thread_id": str(run.id)}}
    existing = await saver.aget_tuple(config)
    if existing is not None:
        emit("checkpoint.load", run_id=str(run.id))
    incoming = None if existing is not None else {
        "run_id": str(run.id),
        "completed_ids": [],
        "phase": "plan",
    }
    saw = False
    async for _chunk in graph.astream(incoming, config):
        saw = True
    if saw:
        emit("checkpoint.save", run_id=str(run.id))
    if await _continue_from_database(run.id):
        saw = True
        await _record_checkpoint(graph, config, run.id)
    _clear_tick_failure(run.id)
    return saw


async def _continue_from_database(run_id: uuid.UUID) -> bool:
    """Keep going from task rows when a checkpoint resume does not finish the run."""

    from app.agents.critic import critique
    from app.evaluation.runner import auto_approve_enabled
    from app.orchestration.coordinator import plan_claimed
    from app.orchestration.graph import _run_configuration
    from app.orchestration.scheduler import research_pass

    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.get_run(run_id)
        if run.status == "CREATED":
            if session.in_transaction():
                await session.commit()
            claimed = await repo.claim_created(run_id)
            if claimed is None:
                return False
            await plan_claimed(
                session,
                claimed.id,
                claimed.version,
                claimed.question,
                _run_configuration(claimed),
            )
            return True
        if run.status == "PLANNING":
            tasks = await repo.list_tasks(run_id)
            if tasks:
                return False
            if session.in_transaction():
                await session.commit()
            await plan_claimed(
                session,
                run.id,
                run.version,
                run.question,
                _run_configuration(run),
            )
            return True
        if run.status == "SYNTHESIZING":
            from app.agents.synthesizer import write_report

            await write_report(session, run_id)
            return True
        if run.status != "RUNNING":
            return False
        tasks = await repo.list_tasks(run_id)
        if session.in_transaction():
            await session.commit()
        research = [task for task in tasks if task.task_type == "research"]
        if any(task.status not in {"completed", "failed"} for task in research):
            return await research_pass(session, run_id=run_id)
        critic = next((task for task in tasks if task.task_type == "critic"), None)
        if critic is not None and critic.status != "completed":
            await critique(session, run_id)
            return True
        opened = await repo.submit_for_approval(run_id)
        if opened is not None and auto_approve_enabled(dict(opened.configuration)):
            await repo.approve_run(run_id, "Evaluation harness auto-approved this run.")
        return opened is not None


async def _record_checkpoint(graph, config: dict[str, object], run_id: uuid.UUID) -> None:
    """Save task progress when the database moved and the graph resume did not."""

    from app.orchestration.graph import _phase

    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.get_run(run_id)
        tasks = await repo.list_tasks(run_id)
        if session.in_transaction():
            await session.commit()
    phase = _phase(run.status, tasks)
    as_node = phase if phase in {"plan", "research", "gate", "synthesize"} else "gate"
    completed = [task.id for task in tasks if task.status == "completed"]
    await graph.aupdate_state(
        config,
        {"run_id": str(run_id), "completed_ids": completed, "phase": phase},
        as_node=as_node,
    )
    emit("checkpoint.save", run_id=str(run_id))


def main() -> None:
    from app.core.logging import setup_logging

    setup_logging()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(os.environ.get("AXIOM_RUN_ID")))


if __name__ == "__main__":
    main()
