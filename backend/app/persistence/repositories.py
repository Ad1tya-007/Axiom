"""Transactional reads and writes for runs, tasks, and tool results.

Status changes compare the expected status and version, then write the event
in the same transaction. Sequence numbers are taken while the run row is locked.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.schemas import Task as PlannedTask
from app.domain.state_machine import InvalidTransition, RunEvent, RunStatus, frontend_status, transition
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

    def __init__(self, run_id: uuid.UUID, message: str | None = None) -> None:
        self.run_id = run_id
        super().__init__(message or f"Run {run_id} did not match the expected status and version.")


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


def _ready_for_gate(tasks: list[ResearchTask]) -> bool:
    research = [task for task in tasks if task.task_type == "research"]
    critic = next((task for task in tasks if task.task_type == "critic"), None)
    if not research or critic is None or critic.status != "completed":
        return False
    return all(task.status in {"completed", "failed"} for task in research)


def _revision_slot(tasks: list[ResearchTask]) -> tuple[str, str]:
    originals = [
        task
        for task in tasks
        if task.task_type == "research" and not task.id.endswith("-revision")
    ]
    originals.sort(key=lambda task: task.id)
    taken = {task.id for task in tasks}
    for task in originals:
        candidate = f"{task.id}-revision"
        if candidate not in taken and len(candidate) <= 32:
            return candidate, task.id
    parent = originals[0].id if originals else "research-1"
    return "human-revision", parent


class ResearchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_run(
        self,
        *,
        question: str,
        configuration: dict[str, object],
        llm_model: str | None = None,
    ) -> ResearchRun:
        now = _now()
        chosen_model = llm_model
        if chosen_model is None and isinstance(configuration.get("model"), str):
            candidate = str(configuration["model"]).strip()
            chosen_model = candidate or None
        run = ResearchRun(
            id=uuid.uuid4(),
            question=question,
            status=RunStatus.CREATED.value,
            configuration=configuration,
            llm_model=chosen_model,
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
        from app.observability.tracing import emit

        emit("run.create", run_id=str(run.id))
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
            run = await self._lock_run(run_id)
            if run.status == RunStatus.CANCELLED.value:
                raise TransitionConflict(run_id, "Run was cancelled.")
            task = await self.session.get(
                ResearchTask, (task_id, run_id), with_for_update=True
            )
            if task is None:
                raise RunNotFound(run_id)
            now = _now()
            task.output_json = output
            task.status = "completed"
            task.completed_at = now
            task.lease_expires_at = None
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

    async def complete_with_report(
        self,
        run_id: uuid.UUID,
        expected_version: int,
        *,
        markdown: str,
        sections: dict[str, object],
        citation_map: dict[str, object],
    ) -> Report:
        """Store the report and complete the run in one transaction."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.SYNTHESIZING.value or run.version != expected_version:
                raise TransitionConflict(run_id)
            now = _now()
            report = Report(
                id=uuid.uuid4(),
                run_id=run_id,
                markdown=markdown,
                structured_sections=sections,
                citation_map=citation_map,
                created_at=now,
            )
            self.session.add(report)
            await self.session.flush()
            synthesis = await self.session.get(ResearchTask, ("synthesis", run_id), with_for_update=True)
            if synthesis is not None:
                synthesis.status = "completed"
                synthesis.attempt_count = max(synthesis.attempt_count, 1)
                synthesis.completed_at = now
                if synthesis.started_at is None:
                    synthesis.started_at = now
                synthesis.version += 1
            new_status = transition(run.status, RunEvent.COMPLETE)
            run.final_report_id = report.id
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.completed_at = now
            run.updated_at = now
            run.version += 1
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.COMPLETE.value,
                payload={"from": RunStatus.SYNTHESIZING.value, "to": new_status.value, "report_id": str(report.id)},
                timestamp=now,
            )
        return report

    async def count_events(self, run_id: uuid.UUID) -> int:
        count = await self.session.scalar(
            select(func.count()).select_from(ExecutionEvent).where(ExecutionEvent.run_id == run_id)
        )
        return int(count or 0)

    async def count_retries(self, run_id: uuid.UUID) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(ExecutionEvent)
            .where(ExecutionEvent.run_id == run_id, ExecutionEvent.event_type == "tool.failed")
        )
        return int(count or 0)

    async def count_evidence(self, run_id: uuid.UUID) -> int:
        count = await self.session.scalar(
            select(func.count()).select_from(Evidence).where(Evidence.run_id == run_id)
        )
        return int(count or 0)

    async def list_runs(
        self, *, limit: int, before: tuple[datetime, uuid.UUID] | None = None
    ) -> list[ResearchRun]:
        statement = select(ResearchRun).order_by(
            ResearchRun.created_at.desc(), ResearchRun.id.desc()
        )
        if before is not None:
            created_at, run_id = before
            statement = statement.where(
                tuple_(ResearchRun.created_at, ResearchRun.id) < tuple_(created_at, run_id)
            )
        statement = statement.limit(limit)
        return list((await self.session.scalars(statement)).all())

    async def count_sources(self, run_id: uuid.UUID) -> int:
        count = await self.session.scalar(
            select(func.count()).select_from(Source).where(Source.run_id == run_id)
        )
        return int(count or 0)

    async def list_tasks(self, run_id: uuid.UUID) -> list[ResearchTask]:
        rows = await self.session.scalars(
            select(ResearchTask)
            .where(ResearchTask.run_id == run_id)
            .order_by(ResearchTask.created_at.asc(), ResearchTask.id.asc())
        )
        return list(rows.all())

    async def list_sources(self, run_id: uuid.UUID) -> list[Source]:
        rows = await self.session.scalars(select(Source).where(Source.run_id == run_id))
        return list(rows.all())

    async def list_evidence(self, run_id: uuid.UUID) -> list[Evidence]:
        rows = await self.session.scalars(select(Evidence).where(Evidence.run_id == run_id))
        return list(rows.all())

    async def claim_created(self, run_id: uuid.UUID) -> ResearchRun | None:
        """Compare-and-set one run from CREATED to PLANNING."""

        async with self.session.begin():
            run = await self.session.get(ResearchRun, run_id, with_for_update=True)
            if run is None or run.status != RunStatus.CREATED.value:
                return None
            await self._mark_planning(run)
        return run

    async def claim_next_created(self) -> ResearchRun | None:
        """Move the oldest CREATED run to PLANNING. A second worker skips the locked row."""

        async with self.session.begin():
            run = await self.session.scalar(
                select(ResearchRun)
                .where(ResearchRun.status == RunStatus.CREATED.value)
                .order_by(ResearchRun.created_at.asc(), ResearchRun.id.asc())
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if run is None:
                return None
            await self._mark_planning(run)
        return run

    async def _mark_planning(self, run: ResearchRun) -> None:
        now = _now()
        new_status = transition(run.status, RunEvent.START_PLANNING)
        run.status = new_status.value
        run.current_phase = frontend_status(new_status).phase
        run.version += 1
        run.updated_at = now
        await self._append_event(
            run_id=run.id,
            event_type=RunEvent.START_PLANNING.value,
            payload={"from": RunStatus.CREATED.value, "to": new_status.value},
            timestamp=now,
        )

    async def fail_run(
        self,
        run_id: uuid.UUID,
        expected_status: RunStatus | str,
        expected_version: int,
        summary: str,
    ) -> ResearchRun:
        async with self.session.begin():
            run = await self._lock_run(run_id)
            current = RunStatus(expected_status)
            if run.status != current.value or run.version != expected_version:
                raise TransitionConflict(run_id)
            now = _now()
            new_status = transition(run.status, RunEvent.FAIL)
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.error_summary = summary
            run.completed_at = now
            run.version += 1
            run.updated_at = now
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.FAIL.value,
                payload={"from": current.value, "to": new_status.value, "error": summary},
                timestamp=now,
            )
        return run

    async def store_plan(
        self, run_id: uuid.UUID, expected_version: int, tasks: list[PlannedTask]
    ) -> ResearchRun:
        """Insert the plan and enter RUNNING in one transaction."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.PLANNING.value or run.version != expected_version:
                raise TransitionConflict(run_id)
            now = _now()
            for index, task in enumerate(tasks):
                status = "ready" if task.task_type == "research" and not task.dependencies else "queued"
                self.session.add(
                    ResearchTask(
                        id=task.id,
                        run_id=run_id,
                        task_type=task.task_type,
                        title=task.title,
                        question=task.question,
                        dependencies=list(task.dependencies),
                        status=status,
                        attempt_count=0,
                        max_attempts=2,
                        assigned_worker=task.assigned_role,
                        input_json={
                            "question": task.question,
                            "dependencies": list(task.dependencies),
                        },
                        created_at=now + timedelta(microseconds=index),
                        version=1,
                    )
                )
            new_status = transition(run.status, RunEvent.ACCEPT_PLAN)
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.started_at = now
            run.version += 1
            run.updated_at = now
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.ACCEPT_PLAN.value,
                payload={"task_ids": [task.id for task in tasks]},
                timestamp=now,
            )
        return run

    async def list_by_status(self, status: str) -> list[ResearchRun]:
        rows = await self.session.scalars(
            select(ResearchRun)
            .where(ResearchRun.status == status)
            .order_by(ResearchRun.created_at.asc(), ResearchRun.id.asc())
        )
        return list(rows.all())

    async def promote_ready(self, run_id: uuid.UUID) -> None:
        """Queued research tasks whose dependencies are completed become ready."""

        async with self.session.begin():
            tasks = list(
                (
                    await self.session.scalars(
                        select(ResearchTask)
                        .where(ResearchTask.run_id == run_id)
                        .with_for_update()
                    )
                ).all()
            )
            by_id = {task.id: task for task in tasks}
            for task in tasks:
                if task.task_type != "research" or task.status != "queued":
                    continue
                if all(by_id[dep].status == "completed" for dep in task.dependencies if dep in by_id):
                    task.status = "ready"

    async def claim_research_task(
        self,
        run_id: uuid.UUID,
        task_id: str,
        *,
        now: datetime,
        lease: timedelta,
    ) -> ResearchTask | None:
        """Compare-and-set a ready task, or an expired running task, to running."""

        async with self.session.begin():
            task = await self.session.get(ResearchTask, (task_id, run_id), with_for_update=True)
            if task is None or task.task_type != "research":
                return None
            lease_open = task.lease_expires_at is not None and task.lease_expires_at > now
            if task.status == "running" and lease_open:
                return None
            if task.status not in {"ready", "running"}:
                return None
            task.status = "running"
            task.attempt_count += 1
            task.lease_expires_at = now + lease
            if task.started_at is None:
                task.started_at = now
            task.version += 1
        return task

    async def refresh_lease(
        self, run_id: uuid.UUID, task_id: str, *, now: datetime, lease: timedelta
    ) -> None:
        async with self.session.begin():
            task = await self.session.get(ResearchTask, (task_id, run_id), with_for_update=True)
            if task is None or task.status != "running":
                return
            task.lease_expires_at = now + lease

    async def set_counters(self, run_id: uuid.UUID, *, iterations: int, tool_calls: int) -> None:
        async with self.session.begin():
            run = await self._lock_run(run_id)
            run.iteration_count = iterations
            run.tool_call_count = tool_calls
            run.updated_at = _now()

    async def fail_task(self, run_id: uuid.UUID, task_id: str, error: dict[str, object]) -> None:
        async with self.session.begin():
            task = await self.session.get(ResearchTask, (task_id, run_id), with_for_update=True)
            if task is None:
                return
            now = _now()
            task.status = "failed"
            task.error_json = error
            task.completed_at = now
            task.lease_expires_at = None
            task.version += 1

    async def set_evidence_support(self, evidence_id: uuid.UUID, support_status: str) -> None:
        async with self.session.begin():
            row = await self.session.get(Evidence, evidence_id)
            if row is not None:
                row.support_status = support_status

    async def list_approvals(self, run_id: uuid.UUID) -> list[Approval]:
        rows = await self.session.scalars(
            select(Approval).where(Approval.run_id == run_id).order_by(Approval.created_at.asc())
        )
        return list(rows.all())

    async def submit_for_approval(self, run_id: uuid.UUID) -> ResearchRun | None:
        """Stop a finished run at the gate. A second call does not add another pending row."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.RUNNING.value:
                return None
            tasks = list(
                (
                    await self.session.scalars(
                        select(ResearchTask).where(ResearchTask.run_id == run_id)
                    )
                ).all()
            )
            if not _ready_for_gate(tasks):
                return None
            pending = await self.session.scalar(
                select(Approval).where(Approval.run_id == run_id, Approval.status == "pending")
            )
            if pending is not None:
                return None
            now = _now()
            new_status = transition(run.status, RunEvent.SUBMIT_FOR_APPROVAL)
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.version += 1
            run.updated_at = now
            self.session.add(
                Approval(
                    id=uuid.uuid4(),
                    run_id=run_id,
                    status="pending",
                    reviewer_instruction="",
                    created_at=now,
                )
            )
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.SUBMIT_FOR_APPROVAL.value,
                payload={"from": RunStatus.RUNNING.value, "to": new_status.value},
                timestamp=now,
            )
        return run

    async def approve_run(self, run_id: uuid.UUID, note: str) -> ResearchRun:
        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.WAITING_APPROVAL.value:
                raise TransitionConflict(run_id)
            approval = await self.session.scalar(
                select(Approval).where(Approval.run_id == run_id, Approval.status == "pending")
            )
            if approval is None:
                raise TransitionConflict(run_id)
            now = _now()
            approval.status = "approved"
            approval.reviewer_instruction = note
            approval.resolved_at = now
            new_status = transition(run.status, RunEvent.APPROVE)
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.version += 1
            run.updated_at = now
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.APPROVE.value,
                payload={"from": RunStatus.WAITING_APPROVAL.value, "to": new_status.value},
                timestamp=now,
            )
        return run

    async def revise_run(self, run_id: uuid.UUID, note: str) -> ResearchRun:
        """One human revision. A second revise on this run conflicts."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.WAITING_APPROVAL.value:
                raise TransitionConflict(run_id)
            already = await self.session.scalar(
                select(Approval).where(Approval.run_id == run_id, Approval.status == "revised")
            )
            if already is not None:
                raise TransitionConflict(run_id, "This run was already revised.")
            approval = await self.session.scalar(
                select(Approval).where(Approval.run_id == run_id, Approval.status == "pending")
            )
            if approval is None:
                raise TransitionConflict(run_id)
            tasks = list(
                (
                    await self.session.scalars(
                        select(ResearchTask).where(ResearchTask.run_id == run_id)
                    )
                ).all()
            )
            task_id, parent_id = _revision_slot(tasks)
            now = _now()
            self.session.add(
                ResearchTask(
                    id=task_id,
                    run_id=run_id,
                    task_type="research",
                    title="Revision requested",
                    question=note,
                    dependencies=[parent_id],
                    status="ready",
                    attempt_count=0,
                    max_attempts=2,
                    assigned_worker="researcher",
                    input_json={"question": note, "dependencies": [parent_id]},
                    created_at=now,
                    version=1,
                )
            )
            approval.status = "revised"
            approval.reviewer_instruction = note
            approval.resolved_at = now
            new_status = transition(run.status, RunEvent.REVISE)
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.version += 1
            run.updated_at = now
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.REVISE.value,
                payload={
                    "from": RunStatus.WAITING_APPROVAL.value,
                    "to": new_status.value,
                    "task_id": task_id,
                },
                timestamp=now,
            )
        return run

    async def pause_run(self, run_id: uuid.UUID) -> ResearchRun:
        """Stop scheduling. A running task with no output returns to ready."""

        async with self.session.begin():
            run = await self._apply_control(run_id, RunEvent.PAUSE, "run.paused")
            now = _now()
            tasks = list(
                (
                    await self.session.scalars(
                        select(ResearchTask)
                        .where(ResearchTask.run_id == run_id)
                        .with_for_update()
                    )
                ).all()
            )
            for task in tasks:
                if task.status != "running":
                    continue
                if task.output_json:
                    task.status = "completed"
                    task.completed_at = task.completed_at or now
                else:
                    task.status = "ready"
                task.lease_expires_at = None
        return run

    async def resume_run(self, run_id: uuid.UUID) -> ResearchRun:
        """Continue scheduling. Completed tasks are not restarted."""

        async with self.session.begin():
            return await self._apply_control(run_id, RunEvent.RESUME, "run.resumed")

    async def cancel_run(self, run_id: uuid.UUID) -> ResearchRun:
        async with self.session.begin():
            run = await self._apply_control(run_id, RunEvent.CANCEL, "run.cancelled")
            run.completed_at = run.completed_at or _now()
        return run

    async def _apply_control(self, run_id: uuid.UUID, event: RunEvent, event_type: str) -> ResearchRun:
        run = await self._lock_run(run_id)
        try:
            new_status = transition(run.status, event)
        except InvalidTransition as exc:
            raise TransitionConflict(run_id, str(exc)) from exc
        now = _now()
        previous = run.status
        run.status = new_status.value
        run.current_phase = frontend_status(new_status).phase
        run.version += 1
        run.updated_at = now
        await self._append_event(
            run_id=run_id,
            event_type=event_type,
            payload={"from": previous, "to": new_status.value, "event": event.value},
            timestamp=now,
        )
        return run

    async def count_tool_calls(self, idempotency_key: str) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(ToolCall)
            .where(ToolCall.idempotency_key == idempotency_key)
        )
        return int(count or 0)

    async def events_after(self, run_id: uuid.UUID, after: int) -> list[ExecutionEvent]:
        rows = await self.session.scalars(
            select(ExecutionEvent)
            .where(ExecutionEvent.run_id == run_id, ExecutionEvent.sequence > after)
            .order_by(ExecutionEvent.sequence.asc())
        )
        return list(rows.all())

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
        from app.observability.tracing import emit

        if "from" in payload and "to" in payload:
            emit("transition", run_id=str(run_id), task_id=task_id or "")
        if event_type in {"approve", "submit_for_approval"}:
            emit("approval", run_id=str(run_id), task_id=task_id or "")
        return event
