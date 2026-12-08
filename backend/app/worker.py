"""Poll active runs. Startup reloads checkpoints and does not rerun completed tasks."""

from __future__ import annotations

import asyncio
import logging
import os
import uuid

from app.orchestration.checkpointing import open_checkpointer
from app.orchestration.graph import build_graph
from app.observability.tracing import emit
from app.orchestration.recovery import is_database_outage, recover_run
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker

logger = logging.getLogger("axiom.worker")
_POLL_SECONDS = 1
_ACTIVE = ("CREATED", "PLANNING", "RUNNING", "SYNTHESIZING")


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
                        logger.exception("worker tick failed")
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
            if run.status in {"PAUSED", "WAITING_APPROVAL"}:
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
        worked = worked or saw
    return worked


async def _continue_from_database(run_id: uuid.UUID) -> bool:
    """Keep going from task rows when a checkpoint resume does not finish the run."""

    from app.agents.critic import critique
    from app.orchestration.scheduler import research_pass

    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.get_run(run_id)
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
