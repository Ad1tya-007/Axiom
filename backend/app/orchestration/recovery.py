"""Startup recovery. Task rows stay the source of truth."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.budgets import ErrorClass, classify_error
from app.orchestration.scheduler import research_pass
from app.persistence.models import ResearchTask, ToolCall
from app.persistence.repositories import ResearchRepository

_ACTIVE = {"PLANNING", "RUNNING", "SYNTHESIZING"}


def is_database_outage(exc: BaseException) -> bool:
    seen: set[int] = set()

    def walk(error: BaseException):
        if id(error) in seen:
            return
        seen.add(id(error))
        yield error
        nested = getattr(error, "exceptions", None)
        if isinstance(nested, tuple):
            for item in nested:
                if isinstance(item, BaseException):
                    yield from walk(item)
        for link in (error.__cause__, error.__context__):
            if isinstance(link, BaseException):
                yield from walk(link)

    return any(_outage_text(item) for item in walk(exc))


def _outage_text(exc: BaseException) -> bool:
    if classify_error(exc) is ErrorClass.SYSTEM:
        return True
    text = f"{type(exc).__name__} {exc}".lower()
    return any(
        token in text
        for token in ("connection refused", "could not connect", "connection reset", "closed")
    )


async def requeue_expired(session: AsyncSession, run_id: uuid.UUID) -> list[str]:
    """Return unfinished tasks to ready. Never touches a completed task."""

    if session.in_transaction():
        await session.commit()
    now = datetime.now(timezone.utc)
    async with session.begin():
        tasks = list(
            (
                await session.scalars(
                    select(ResearchTask).where(ResearchTask.run_id == run_id).with_for_update()
                )
            ).all()
        )
        requeued: list[str] = []
        for task in tasks:
            if task.status == "completed" or task.task_type not in {"research", "critic"}:
                continue
            never_started = task.started_at is None and task.status == "running"
            lease_expired = task.status == "running" and (
                task.lease_expires_at is None or task.lease_expires_at <= now
            )
            if never_started or lease_expired:
                task.status = "ready" if task.task_type == "research" else "queued"
                task.lease_expires_at = None
                task.version += 1
                requeued.append(task.id)
        return requeued


async def recover_run(session: AsyncSession, run_id: uuid.UUID) -> None:
    repo = ResearchRepository(session)
    run = await repo.get_run(run_id)
    if run.status not in _ACTIVE:
        return
    await requeue_expired(session, run_id)


async def deliver_task(session: AsyncSession, run_id: uuid.UUID, task_id: str) -> dict[str, object] | None:
    """Run a task once. A second delivery reloads the stored output."""

    repo = ResearchRepository(session)
    task = await repo.get_task(run_id, task_id)
    if task is not None and task.status == "completed" and task.output_json is not None:
        return task.output_json
    await research_pass(session, run_id=run_id)
    if session.in_transaction():
        await session.commit()
    task = await repo.get_task(run_id, task_id)
    if task is None:
        return None
    return task.output_json


async def committed_tool_calls(session: AsyncSession, run_id: uuid.UUID, task_id: str) -> int:
    rows = await session.scalars(
        select(ToolCall.id).where(
            ToolCall.run_id == run_id,
            ToolCall.task_id == task_id,
            ToolCall.status == "committed",
        )
    )
    return len(list(rows.all()))
