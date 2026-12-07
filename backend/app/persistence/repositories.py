"""Transactional reads and writes for runs, tasks, and tool results.

Status changes compare the expected status and version, then write the event
in the same transaction. Sequence numbers are taken while the run row is locked.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.state_machine import RunEvent, RunStatus, frontend_status, transition
from app.persistence.models import (
    Approval,
    Evidence,
    ExecutionEvent,
    Report,
    ResearchRun,
    ResearchTask,
    Source,
    ToolCall,
)


class TransitionConflict(Exception):
    """Another writer already changed this run's status or version."""

    def __init__(self, run_id: uuid.UUID) -> None:
        self.run_id = run_id
        super().__init__(f"Run {run_id} did not match the expected status and version.")


class RunNotFound(Exception):
    def __init__(self, run_id: uuid.UUID) -> None:
        self.run_id = run_id
        super().__init__(f"Run {run_id} was not found.")


@dataclass(frozen=True)
class NewSource:
    url: str
    title: str
    domain: str
    publisher: str
    content_hash: str
    excerpt: str
    fetch_status: str
    canonical_url: str | None = None


@dataclass(frozen=True)
class NewEvidence:
    source_index: int
    claim: str
    passage: str
    evidence_type: str
    support_status: str
    confidence: Decimal


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ResearchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_run(self, *, question: str, configuration: dict[str, object]) -> ResearchRun:
        now = _now()
        run = ResearchRun(
            id=uuid.uuid4(),
            question=question,
            status=RunStatus.CREATED.value,
            configuration=configuration,
            schema_version=1,
            created_at=now,
            updated_at=now,
            current_phase=frontend_status(RunStatus.CREATED).phase,
            iteration_count=0,
            tool_call_count=0,
            version=1,
        )
        async with self.session.begin():
            self.session.add(run)
        return run

    async def get_run(self, run_id: uuid.UUID) -> ResearchRun:
        run = await self.session.get(ResearchRun, run_id)
        if run is None:
            raise RunNotFound(run_id)
        return run

    async def create_task(
        self,
        *,
        run_id: uuid.UUID,
        task_id: str,
        task_type: str,
        title: str,
        question: str,
        dependencies: list[str],
        assigned_worker: str,
        max_attempts: int = 2,
    ) -> ResearchTask:
        task = ResearchTask(
            id=task_id,
            run_id=run_id,
            task_type=task_type,
            title=title,
            question=question,
            dependencies=dependencies,
            status="queued",
            attempt_count=0,
            max_attempts=max_attempts,
            assigned_worker=assigned_worker,
            created_at=_now(),
            version=1,
        )
        async with self.session.begin():
            self.session.add(task)
        return task

    async def get_task(self, run_id: uuid.UUID, task_id: str) -> ResearchTask | None:
        return await self.session.get(ResearchTask, (task_id, run_id))

    async def apply_transition(
        self,
        run_id: uuid.UUID,
        expected_status: RunStatus | str,
        expected_version: int,
        event: RunEvent | str,
    ) -> ResearchRun:
        """Update the run only when status and version still match, and record the event."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            current = RunStatus(expected_status)
            if run.status != current.value or run.version != expected_version:
                raise TransitionConflict(run_id)
            new_status = transition(run.status, event)
            now = _now()
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.version = expected_version + 1
            run.updated_at = now
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent(event).value,
                payload={
                    "from": current.value,
                    "to": new_status.value,
                    "event": RunEvent(event).value,
                },
                timestamp=now,
            )
        return run

    async def commit_task_success(
        self,
        *,
        run_id: uuid.UUID,
        task_id: str,
        output: dict[str, object],
        sources: list[NewSource],
        evidence: list[NewEvidence],
    ) -> ResearchTask:
        """Store the task output, its sources, its evidence, and the completion event together."""

        async with self.session.begin():
            task = await self.session.get(
                ResearchTask, (task_id, run_id), with_for_update=True
            )
            if task is None:
                raise RunNotFound(run_id)
            now = _now()
            task.output_json = output
            task.status = "completed"
            task.completed_at = now
            task.version += 1
            stored_sources: list[Source] = []
            for item in sources:
                source = Source(
                    id=uuid.uuid4(),
                    run_id=run_id,
                    url=item.url,
                    canonical_url=item.canonical_url,
                    title=item.title,
                    domain=item.domain,
                    publisher=item.publisher,
                    retrieved_at=now,
                    content_hash=item.content_hash,
                    excerpt=item.excerpt,
                    fetch_status=item.fetch_status,
                )
                self.session.add(source)
                await self.session.flush()
                stored_sources.append(source)
                for proof in evidence:
                    if proof.source_index != len(stored_sources) - 1:
                        continue
                    self.session.add(
                        Evidence(
                            id=uuid.uuid4(),
                            run_id=run_id,
                            task_id=task_id,
                            source_id=source.id,
                            claim=proof.claim,
                            passage=proof.passage,
                            evidence_type=proof.evidence_type,
                            support_status=proof.support_status,
                            confidence=proof.confidence,
                            confidence_label="model_estimated",
                            created_at=now,
                        )
                    )
                    await self.session.flush()
            await self._append_event(
                run_id=run_id,
                task_id=task_id,
                event_type="task.completed",
                payload={"task_id": task_id},
                timestamp=now,
            )
        return task

    async def commit_tool_result(
        self,
        *,
        run_id: uuid.UUID,
        task_id: str,
        attempt: int,
        tool_name: str,
        idempotency_key: str,
        request: dict[str, object],
        response: dict[str, object],
    ) -> ToolCall:
        """Insert the tool result, or return the row already stored for this key."""

        async with self.session.begin():
            existing = await self.session.scalar(
                select(ToolCall)
                .where(ToolCall.idempotency_key == idempotency_key)
                .with_for_update()
            )
            if existing is not None:
                return existing
            now = _now()
            row = ToolCall(
                id=uuid.uuid4(),
                run_id=run_id,
                task_id=task_id,
                attempt=attempt,
                tool_name=tool_name,
                idempotency_key=idempotency_key,
                status="committed",
                request_json=request,
                response_json=response,
                created_at=now,
                committed_at=now,
            )
            self.session.add(row)
        return row

    async def create_approval(
        self, *, run_id: uuid.UUID, status: str, reviewer_instruction: str
    ) -> Approval:
        approval = Approval(
            id=uuid.uuid4(),
            run_id=run_id,
            status=status,
            reviewer_instruction=reviewer_instruction,
            created_at=_now(),
        )
        async with self.session.begin():
            self.session.add(approval)
        return approval

    async def create_report(
        self,
        *,
        run_id: uuid.UUID,
        markdown: str,
        structured_sections: dict[str, object],
        citation_map: dict[str, object],
    ) -> Report:
        report = Report(
            id=uuid.uuid4(),
            run_id=run_id,
            markdown=markdown,
            structured_sections=structured_sections,
            citation_map=citation_map,
            created_at=_now(),
        )
        async with self.session.begin():
            self.session.add(report)
        return report

    async def count_events(self, run_id: uuid.UUID) -> int:
        count = await self.session.scalar(
            select(func.count()).select_from(ExecutionEvent).where(ExecutionEvent.run_id == run_id)
        )
        return int(count or 0)

    async def count_evidence(self, run_id: uuid.UUID) -> int:
        count = await self.session.scalar(
            select(func.count()).select_from(Evidence).where(Evidence.run_id == run_id)
        )
        return int(count or 0)

    async def count_tool_calls(self, idempotency_key: str) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(ToolCall)
            .where(ToolCall.idempotency_key == idempotency_key)
        )
        return int(count or 0)

    async def _lock_run(self, run_id: uuid.UUID) -> ResearchRun:
        run = await self.session.get(ResearchRun, run_id, with_for_update=True)
        if run is None:
            raise RunNotFound(run_id)
        return run

    async def _append_event(
        self,
        *,
        run_id: uuid.UUID,
        event_type: str,
        payload: dict[str, object],
        timestamp: datetime,
        task_id: str | None = None,
    ) -> ExecutionEvent:
        await self._lock_run(run_id)
        current = await self.session.scalar(
            select(func.max(ExecutionEvent.sequence)).where(ExecutionEvent.run_id == run_id)
        )
        event = ExecutionEvent(
            id=uuid.uuid4(),
            run_id=run_id,
            task_id=task_id,
            sequence=int(current or 0) + 1,
            event_type=event_type,
            timestamp=timestamp,
            payload=payload,
        )
        self.session.add(event)
        return event
