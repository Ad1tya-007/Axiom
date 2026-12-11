"""Server-sent activity frames. Replay and live frames share the same id."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.events.publisher import activity
from app.persistence.models import ExecutionEvent
from app.persistence.repositories import ResearchRepository, RunNotFound

HEARTBEAT_SECONDS = 15.0
ACTIVE_POLL_SECONDS = 0.25
TERMINAL_POLL_SECONDS = 2.0
_TERMINAL_STATUSES = frozenset({"COMPLETED", "FAILED", "CANCELLED"})


def format_frame(event: ExecutionEvent, task_label: str | None) -> str:
    data = json.dumps(activity(event, task_label), separators=(",", ":"))
    return f"id: {event.sequence}\nevent: activity\ndata: {data}\n\n"


async def frames(
    maker: async_sessionmaker[AsyncSession],
    run_id: uuid.UUID,
    after: int,
    *,
    heartbeat: float = HEARTBEAT_SECONDS,
    stop: asyncio.Event | None = None,
    once: bool = False,
    poll_interval: float = ACTIVE_POLL_SECONDS,
    terminal_poll_interval: float = TERMINAL_POLL_SECONDS,
) -> AsyncIterator[str]:
    """Replay events after ``after``, then follow new ones. `: ping` is a comment.

    Terminal runs keep the stream open with a slower poll interval rather than
    closing with EOF, because browser ``EventSource`` treats EOF as an error and
    reconnects in a loop (and failed runs can be resumed from the same view).
    """

    last = after
    pinged = time.monotonic()
    while stop is None or not stop.is_set():
        terminal = False
        async with maker() as session:
            repo = ResearchRepository(session)
            rows = await repo.events_after(run_id, last)
            labels = await _labels(repo, run_id, rows)
            if not rows and not once:
                try:
                    run = await repo.get_run(run_id)
                except RunNotFound:
                    return
                terminal = run.status in _TERMINAL_STATUSES
        for event in rows:
            yield format_frame(event, labels.get(event.task_id or ""))
            last = event.sequence
            pinged = time.monotonic()
        if once:
            return
        if time.monotonic() - pinged >= heartbeat:
            yield ": ping\n\n"
            pinged = time.monotonic()
        interval = terminal_poll_interval if terminal else poll_interval
        await asyncio.sleep(max(0.01, min(interval, heartbeat)))


async def _labels(repo: ResearchRepository, run_id: uuid.UUID, rows: list[ExecutionEvent]) -> dict[str, str]:
    labels: dict[str, str] = {}
    for event in rows:
        if event.task_id and event.task_id not in labels:
            task = await repo.get_task(run_id, event.task_id)
            if task is not None:
                labels[event.task_id] = task.title
    return labels
