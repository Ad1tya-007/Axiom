"""Transactional reads and writes for runs, tasks, and tool results.

Status changes compare the expected status and version, then write the event
in the same transaction. Sequence numbers are taken while the run row is locked.
"""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import String, cast, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.sessions import generate_opaque_token, hash_token
from app.domain.budgets import REPLAN_CAP, WALL_CLOCK
from app.domain.graph_validation import validate_human_plan
from app.domain.schemas import (
    EditablePlanTask,
    SeedDocumentInput,
    Task as PlannedTask,
    plan_approval_required,
)
from app.tools.seeds import MAX_SEED_DOCUMENTS
from app.domain.snapshots import compute_evidence_snapshot, compute_plan_snapshot
from app.domain.run_list_query import escape_like_pattern
from app.domain.state_machine import (
    InvalidTransition,
    RunEvent,
    RunStatus,
    frontend_status,
    transition,
    transition_failed_resume,
)
from app.persistence.models import (
    Approval,
    Evidence,
    ExecutionEvent,
    Report,
    ReportShareLink,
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


class SnapshotMismatch(TransitionConflict):
    """The persisted evidence no longer matches the approved evidence snapshot."""


class InvalidApprovalDecision(ValueError):
    """An approval or revision request contained invalid exclusions or targets."""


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
    metadata_json: dict[str, object] | None = None


@dataclass(frozen=True)
class NewEvidence:
    source_index: int
    claim: str
    passage: str
    evidence_type: str
    support_status: str
    confidence: Decimal


@dataclass(frozen=True)
class ExistingSourceEvidence:
    source_id: uuid.UUID
    claim: str
    passage: str
    evidence_type: str
    support_status: str
    confidence: Decimal


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _deps_completed(task: ResearchTask, by_id: dict[str, ResearchTask]) -> bool:
    return all(by_id[dep].status == "completed" for dep in task.dependencies if dep in by_id)


def _ready_or_queued(task: ResearchTask, by_id: dict[str, ResearchTask]) -> str:
    return "ready" if _deps_completed(task, by_id) else "queued"


def _reset_task(task: ResearchTask, *, status: str, clear_output: bool = False) -> None:
    task.status = status
    task.attempt_count = 0
    task.error_json = None
    if clear_output:
        task.output_json = None
    task.started_at = None
    task.completed_at = None
    task.lease_expires_at = None
    task.version += 1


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


def _unique_revision_task_id(target_id: str, taken: set[str]) -> str:
    base = f"{target_id}-revision"
    if len(base) <= 128 and base not in taken:
        return base
    suffix_num = 2
    while True:
        suffix = f"-revision-{suffix_num}"
        prefix = target_id[: max(1, 128 - len(suffix))]
        candidate = f"{prefix}{suffix}"
        if candidate not in taken:
            return candidate
        suffix_num += 1


class ResearchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_run(
        self,
        *,
        question: str,
        configuration: dict[str, object],
        llm_model: str | None = None,
        user_id: uuid.UUID | None = None,
        parent_run_id: uuid.UUID | None = None,
    ) -> ResearchRun:
        now = _now()
        chosen_model = llm_model
        if chosen_model is None and isinstance(configuration.get("model"), str):
            candidate = str(configuration["model"]).strip()
            chosen_model = candidate or None
        run = ResearchRun(
            id=uuid.uuid4(),
            user_id=user_id,
            parent_run_id=parent_run_id,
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
        existing_evidence: Sequence[ExistingSourceEvidence] = (),
        expected_attempt: int | None = None,
        expected_version: int | None = None,
        extra_events: Sequence[tuple[str, dict[str, object]]] = (),
    ) -> ResearchTask:
        """Store the task output, its sources, its evidence, and the completion event together."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.RUNNING.value:
                raise TransitionConflict(
                    run_id,
                    f"Cannot commit task {task_id} while run is {run.status}.",
                )
            task = await self.session.get(
                ResearchTask, (task_id, run_id), with_for_update=True
            )
            if task is None:
                raise RunNotFound(run_id)
            if task.status != "running":
                raise TransitionConflict(
                    run_id,
                    f"Task {task_id} is not running (status={task.status}).",
                )
            if expected_attempt is not None and task.attempt_count != expected_attempt:
                raise TransitionConflict(
                    run_id,
                    f"Task {task_id} attempt mismatch (expected {expected_attempt}, current {task.attempt_count}).",
                )
            if expected_version is not None and task.version != expected_version:
                raise TransitionConflict(
                    run_id,
                    f"Task {task_id} version mismatch (expected {expected_version}, current {task.version}).",
                )
            now = _now()
            task.output_json = output
            task.status = "completed"
            task.completed_at = now
            task.lease_expires_at = None
            task.version += 1
            stored_sources: list[Source] = []
            for item in sources:
                existing_source: Source | None = None
                if item.canonical_url:
                    existing_source = await self.session.scalar(
                        select(Source).where(
                            Source.run_id == run_id,
                            Source.canonical_url == item.canonical_url,
                        )
                    )
                if existing_source is not None:
                    source = existing_source
                else:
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
                        metadata_json=item.metadata_json,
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
            for proof in existing_evidence:
                self.session.add(
                    Evidence(
                        id=uuid.uuid4(),
                        run_id=run_id,
                        task_id=task_id,
                        source_id=proof.source_id,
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
            for event_type, event_payload in extra_events:
                await self._append_event(
                    run_id=run_id,
                    task_id=task_id,
                    event_type=event_type,
                    payload=dict(event_payload),
                    timestamp=now,
                )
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
        latency_ms: int | None = None,
        retry_count: int = 0,
        cache_hits: int = 0,
        error_message: str | None = None,
        policy_blocked: bool = False,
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
                latency_ms=latency_ms,
                retry_count=retry_count,
                cache_hits=cache_hits,
                error_message=error_message,
                policy_blocked=policy_blocked,
                created_at=now,
                committed_at=now,
            )
            self.session.add(row)
        return row

    async def create_approval(
        self,
        *,
        run_id: uuid.UUID,
        status: str,
        reviewer_instruction: str,
        gate_type: str = "evidence",
    ) -> Approval:
        approval = Approval(
            id=uuid.uuid4(),
            run_id=run_id,
            gate_type=gate_type,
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
            approved = await self._approved_approval_in_tx(run_id)
            if approved is not None and approved.evidence_snapshot_hash is not None:
                pinned_sources, pinned_evidence, critic = await self._load_pinned_snapshot_rows(
                    run_id, approved
                )
                expected_source_ids = approved.snapshot_source_ids or []
                expected_evidence_ids = approved.snapshot_evidence_ids or []
                if (
                    len(pinned_sources) != len(expected_source_ids)
                    or len(pinned_evidence) != len(expected_evidence_ids)
                ):
                    raise SnapshotMismatch(
                        run_id,
                        "Approved evidence snapshot rows are missing before report commit.",
                    )
                current = compute_evidence_snapshot(pinned_sources, pinned_evidence, critic)
                if current.digest != approved.evidence_snapshot_hash:
                    raise SnapshotMismatch(
                        run_id,
                        "Approved evidence snapshot changed before report commit.",
                    )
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
        self,
        *,
        limit: int,
        before: tuple[datetime, uuid.UUID] | None = None,
        user_id: uuid.UUID | None = None,
        query: str | None = None,
        statuses: tuple[str, ...] | None = None,
        model: str | None = None,
    ) -> list[ResearchRun]:
        statement = select(ResearchRun).order_by(
            ResearchRun.created_at.desc(), ResearchRun.id.desc()
        )
        if user_id is not None:
            statement = statement.where(ResearchRun.user_id == user_id)
        if query:
            pattern = f"%{escape_like_pattern(query)}%"
            statement = statement.where(
                or_(
                    ResearchRun.question.ilike(pattern, escape="\\"),
                    cast(ResearchRun.id, String).ilike(pattern, escape="\\"),
                )
            )
        if statuses:
            statement = statement.where(ResearchRun.status.in_(statuses))
        if model:
            statement = statement.where(
                or_(
                    ResearchRun.llm_model == model,
                    ResearchRun.configuration["model"].as_string() == model,
                )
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

    async def get_parent_run(
        self,
        parent_run_id: uuid.UUID | None,
        *,
        user_id: uuid.UUID | None = None,
    ) -> ResearchRun | None:
        if parent_run_id is None:
            return None
        parent = await self.session.get(ResearchRun, parent_run_id)
        if parent is None:
            return None
        if user_id is not None and parent.user_id != user_id:
            return None
        return parent

    async def list_follow_ups(
        self,
        parent_run_id: uuid.UUID,
        *,
        user_id: uuid.UUID | None = None,
    ) -> list[ResearchRun]:
        statement = (
            select(ResearchRun)
            .where(ResearchRun.parent_run_id == parent_run_id)
            .order_by(ResearchRun.created_at.asc(), ResearchRun.id.asc())
        )
        if user_id is not None:
            statement = statement.where(ResearchRun.user_id == user_id)
        return list((await self.session.scalars(statement)).all())

    async def count_follow_ups_by_parent(
        self,
        parent_ids: Sequence[uuid.UUID],
        *,
        user_id: uuid.UUID | None = None,
    ) -> dict[uuid.UUID, int]:
        if not parent_ids:
            return {}
        statement = (
            select(ResearchRun.parent_run_id, func.count(ResearchRun.id))
            .where(ResearchRun.parent_run_id.in_(list(parent_ids)))
            .group_by(ResearchRun.parent_run_id)
        )
        if user_id is not None:
            statement = statement.where(ResearchRun.user_id == user_id)
        rows = (await self.session.execute(statement)).all()
        return {
            parent_id: int(count)
            for parent_id, count in rows
            if parent_id is not None
        }

    async def get_runs_summary(
        self,
        *,
        user_id: uuid.UUID | None = None,
        pending_limit: int = 20,
    ) -> dict[str, object]:
        """Compute auth-scoped workspace summary stats, citation coverage, and pending approvals."""

        active_statuses = (
            RunStatus.CREATED.value,
            RunStatus.PLANNING.value,
            RunStatus.RUNNING.value,
            RunStatus.SYNTHESIZING.value,
        )
        pending_statuses = (
            RunStatus.WAITING_PLAN_APPROVAL.value,
            RunStatus.WAITING_APPROVAL.value,
        )

        status_stmt = select(ResearchRun.status, func.count()).group_by(ResearchRun.status)
        if user_id is not None:
            status_stmt = status_stmt.where(ResearchRun.user_id == user_id)
        status_rows = (await self.session.execute(status_stmt)).all()
        counts_by_status = {str(status): int(count) for status, count in status_rows}

        total_runs = sum(counts_by_status.values())
        completed_runs = counts_by_status.get(RunStatus.COMPLETED.value, 0)
        active_runs = sum(counts_by_status.get(status, 0) for status in active_statuses)
        pending_plan = counts_by_status.get(RunStatus.WAITING_PLAN_APPROVAL.value, 0)
        pending_evidence = counts_by_status.get(RunStatus.WAITING_APPROVAL.value, 0)
        pending_total = pending_plan + pending_evidence

        duration_stmt = select(
            ResearchRun.started_at, ResearchRun.completed_at, ResearchRun.updated_at
        ).where(
            ResearchRun.started_at.is_not(None),
            ResearchRun.status.notin_(active_statuses + pending_statuses),
        )
        if user_id is not None:
            duration_stmt = duration_stmt.where(ResearchRun.user_id == user_id)
        duration_rows = (await self.session.execute(duration_stmt)).all()
        durations_ms: list[int] = []
        for started_at, completed_at, updated_at in duration_rows:
            end = completed_at or updated_at
            if started_at is None or end is None:
                continue
            elapsed = int((end - started_at).total_seconds() * 1000)
            if elapsed >= 0:
                durations_ms.append(elapsed)
        durations_ms.sort()
        median_duration_ms: int | None
        if not durations_ms:
            median_duration_ms = None
        else:
            mid = len(durations_ms) // 2
            if len(durations_ms) % 2 == 1:
                median_duration_ms = durations_ms[mid]
            else:
                median_duration_ms = round((durations_ms[mid - 1] + durations_ms[mid]) / 2)

        report_stmt = (
            select(Report.structured_sections)
            .join(ResearchRun, ResearchRun.final_report_id == Report.id)
        )
        if user_id is not None:
            report_stmt = report_stmt.where(ResearchRun.user_id == user_id)
        section_rows = (await self.session.scalars(report_stmt)).all()
        cited_total = 0
        claims_total = 0
        report_count = 0
        for sections in section_rows:
            report_count += 1
            if not isinstance(sections, dict):
                continue
            coverage = sections.get("citationCoverage")
            if not isinstance(coverage, dict):
                continue
            cited = coverage.get("cited")
            claims = coverage.get("claims")
            if isinstance(cited, (int, float)) and not isinstance(cited, bool) and cited >= 0:
                cited_total += int(cited)
            if isinstance(claims, (int, float)) and not isinstance(claims, bool) and claims >= 0:
                claims_total += int(claims)

        pending_stmt = (
            select(ResearchRun)
            .where(ResearchRun.status.in_(pending_statuses))
            .order_by(ResearchRun.updated_at.desc(), ResearchRun.id.desc())
            .limit(pending_limit)
        )
        if user_id is not None:
            pending_stmt = pending_stmt.where(ResearchRun.user_id == user_id)
        pending_runs = list((await self.session.scalars(pending_stmt)).all())

        return {
            "totalRuns": total_runs,
            "completedRuns": completed_runs,
            "activeRuns": active_runs,
            "pendingReviewCount": pending_total,
            "pendingPlanApprovalCount": pending_plan,
            "pendingEvidenceApprovalCount": pending_evidence,
            "medianDurationMs": median_duration_ms,
            "citationCoverage": {
                "cited": cited_total,
                "claims": claims_total,
                "reportCount": report_count,
            },
            "pendingRuns": pending_runs,
        }

    async def delete_run(self, run_id: uuid.UUID) -> None:
        """Delete a non-active run and its cascaded artifacts while keeping billing audit rows."""

        active_statuses = {
            RunStatus.CREATED.value,
            RunStatus.PLANNING.value,
            RunStatus.RUNNING.value,
            RunStatus.SYNTHESIZING.value,
        }
        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status in active_statuses:
                raise TransitionConflict(
                    run_id,
                    "Active runs cannot be deleted while running. Cancel the run first.",
                )
            if run.final_report_id is not None:
                run.final_report_id = None
                await self.session.flush()
            await self.session.delete(run)

    async def list_tasks(self, run_id: uuid.UUID) -> list[ResearchTask]:
        rows = await self.session.scalars(
            select(ResearchTask)
            .where(ResearchTask.run_id == run_id)
            .order_by(ResearchTask.created_at.asc(), ResearchTask.id.asc())
        )
        return list(rows.all())

    async def list_sources(self, run_id: uuid.UUID) -> list[Source]:
        rows = await self.session.scalars(
            select(Source)
            .where(Source.run_id == run_id)
            .order_by(Source.retrieved_at.asc(), Source.id.asc())
        )
        return list(rows.all())

    async def list_sources_by_ids(
        self, run_id: uuid.UUID, source_ids: Sequence[str | uuid.UUID]
    ) -> list[Source]:
        parsed = [value if isinstance(value, uuid.UUID) else uuid.UUID(str(value)) for value in source_ids]
        if not parsed:
            return []
        rows = await self.session.scalars(
            select(Source)
            .where(Source.run_id == run_id, Source.id.in_(parsed))
            .order_by(Source.retrieved_at.asc(), Source.id.asc())
            .execution_options(populate_existing=True)
        )
        return list(rows.all())

    async def list_evidence(self, run_id: uuid.UUID) -> list[Evidence]:
        rows = await self.session.scalars(
            select(Evidence)
            .where(Evidence.run_id == run_id)
            .order_by(Evidence.created_at.asc(), Evidence.id.asc())
        )
        return list(rows.all())

    async def list_tool_calls(self, run_id: uuid.UUID) -> list[ToolCall]:
        rows = await self.session.scalars(
            select(ToolCall)
            .where(ToolCall.run_id == run_id)
            .order_by(ToolCall.created_at.asc(), ToolCall.id.asc())
        )
        return list(rows.all())

    async def list_evidence_by_ids(
        self, run_id: uuid.UUID, evidence_ids: Sequence[str | uuid.UUID]
    ) -> list[Evidence]:
        parsed = [value if isinstance(value, uuid.UUID) else uuid.UUID(str(value)) for value in evidence_ids]
        if not parsed:
            return []
        rows = await self.session.scalars(
            select(Evidence)
            .where(Evidence.run_id == run_id, Evidence.id.in_(parsed))
            .order_by(Evidence.created_at.asc(), Evidence.id.asc())
            .execution_options(populate_existing=True)
        )
        return list(rows.all())

    async def get_approved_approval(self, run_id: uuid.UUID) -> Approval | None:
        return await self._approved_approval_in_tx(run_id)

    async def _approved_approval_in_tx(self, run_id: uuid.UUID) -> Approval | None:
        return await self.session.scalar(
            select(Approval)
            .where(
                Approval.run_id == run_id,
                Approval.gate_type == "evidence",
                Approval.status == "approved",
            )
            .order_by(Approval.resolved_at.desc(), Approval.created_at.desc(), Approval.id.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )

    async def _critic_in_tx(
        self, run_id: uuid.UUID, tasks: Sequence[ResearchTask] | None = None
    ) -> ResearchTask | None:
        if tasks is not None:
            named = next((task for task in tasks if task.id == "critic"), None)
            if named is not None:
                return named
            return next((task for task in tasks if task.task_type == "critic"), None)
        named = await self.session.get(ResearchTask, ("critic", run_id), populate_existing=True)
        if named is not None:
            return named
        return await self.session.scalar(
            select(ResearchTask)
            .where(ResearchTask.run_id == run_id, ResearchTask.task_type == "critic")
            .limit(1)
            .execution_options(populate_existing=True)
        )

    async def _load_pinned_snapshot_rows(
        self, run_id: uuid.UUID, approval: Approval
    ) -> tuple[list[Source], list[Evidence], ResearchTask | None]:
        sources = await self.list_sources_by_ids(run_id, approval.snapshot_source_ids or [])
        evidence = await self.list_evidence_by_ids(run_id, approval.snapshot_evidence_ids or [])
        critic = await self._critic_in_tx(run_id)
        return sources, evidence, critic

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
        """Insert the plan and enter RUNNING (or WAITING_PLAN_APPROVAL when enabled) in one transaction."""

        from app.evaluation.runner import auto_approve_enabled

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.PLANNING.value or run.version != expected_version:
                raise TransitionConflict(run_id)
            now = _now()
            configuration = dict(run.configuration)
            require_plan_approval = plan_approval_required(configuration) and not auto_approve_enabled(
                configuration
            )
            stored_rows: list[ResearchTask] = []
            for index, task in enumerate(tasks):
                status = (
                    "queued"
                    if require_plan_approval
                    else ("ready" if task.task_type == "research" and not task.dependencies else "queued")
                )
                row = ResearchTask(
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
                        "expected_evidence": task.expected_evidence,
                    },
                    created_at=now + timedelta(microseconds=index),
                    version=1,
                )
                self.session.add(row)
                stored_rows.append(row)
            if require_plan_approval:
                plan_snapshot = compute_plan_snapshot(stored_rows)
                new_status = transition(run.status, RunEvent.SUBMIT_PLAN_FOR_APPROVAL)
                run.status = new_status.value
                run.current_phase = frontend_status(new_status).phase
                run.version += 1
                run.updated_at = now
                self.session.add(
                    Approval(
                        id=uuid.uuid4(),
                        run_id=run_id,
                        gate_type="plan",
                        status="pending",
                        reviewer_instruction="",
                        plan_snapshot_hash=plan_snapshot.digest,
                        proposed_payload_json={
                            "tasks": [
                                {
                                    "id": task.id,
                                    "taskType": task.task_type,
                                    "title": task.title,
                                    "question": task.question,
                                    "dependencies": list(task.dependencies),
                                    "expectedEvidence": task.expected_evidence,
                                }
                                for task in tasks
                            ]
                        },
                        created_at=now,
                    )
                )
                await self._append_event(
                    run_id=run_id,
                    event_type=RunEvent.SUBMIT_PLAN_FOR_APPROVAL.value,
                    payload={
                        "from": RunStatus.PLANNING.value,
                        "to": new_status.value,
                        "task_ids": [task.id for task in tasks],
                        "plan_snapshot_hash": plan_snapshot.digest,
                    },
                    timestamp=now,
                )
            else:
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

    async def approve_plan_run(
        self,
        run_id: uuid.UUID,
        note: str = "",
        *,
        expected_snapshot_hash: str | None = None,
        edited_tasks: Sequence[EditablePlanTask] | None = None,
        allowed_domains: list[str] | None = None,
        blocked_domains: list[str] | None = None,
        seed_urls: list[str] | None = None,
        seed_documents: Sequence[SeedDocumentInput] | None = None,
    ) -> ResearchRun:
        """Approve a pending plan (with optional inline edits and domain guardrails) and start execution."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.WAITING_PLAN_APPROVAL.value:
                raise TransitionConflict(run_id)
            approval = await self.session.scalar(
                select(Approval)
                .where(
                    Approval.run_id == run_id,
                    Approval.gate_type == "plan",
                    Approval.status == "pending",
                )
                .with_for_update()
            )
            if approval is None:
                raise TransitionConflict(run_id)
            tasks = list(
                (
                    await self.session.scalars(
                        select(ResearchTask)
                        .where(ResearchTask.run_id == run_id)
                        .order_by(ResearchTask.created_at.asc(), ResearchTask.id.asc())
                        .with_for_update()
                    )
                ).all()
            )
            if approval.plan_snapshot_hash is not None:
                if (
                    expected_snapshot_hash is not None
                    and expected_snapshot_hash != approval.plan_snapshot_hash
                ):
                    raise SnapshotMismatch(
                        run_id,
                        "Plan snapshot hash does not match the current plan.",
                    )
                current_snapshot = compute_plan_snapshot(tasks)
                if current_snapshot.digest != approval.plan_snapshot_hash:
                    raise SnapshotMismatch(
                        run_id,
                        "Plan changed after the plan approval gate opened.",
                    )
            elif expected_snapshot_hash is not None:
                raise SnapshotMismatch(
                    run_id,
                    "Pending plan approval is not bound to a plan snapshot.",
                )

            now = _now()
            pre_hash = approval.plan_snapshot_hash
            plan_diff: dict[str, object] = {"added": [], "removed": [], "modified": []}
            final_tasks: list[ResearchTask]

            if edited_tasks is not None:
                critic_row = await self._critic_in_tx(run_id, tasks)
                synthesis_row = next((t for t in tasks if t.task_type == "synthesis"), None)
                if critic_row is None or synthesis_row is None:
                    raise TransitionConflict(run_id, "Plan is missing critic or synthesis task.")
                used_ids = {t.id for t in tasks} | {
                    item.id for item in edited_tasks if item.id is not None
                }
                next_num = 1
                research_models: list[PlannedTask] = []
                for item in edited_tasks:
                    task_id = item.id
                    if task_id is None:
                        while f"research-{next_num}" in used_ids:
                            next_num += 1
                        task_id = f"research-{next_num}"
                        used_ids.add(task_id)
                        next_num += 1
                    research_models.append(
                        PlannedTask(
                            id=task_id,
                            task_type="research",
                            title=item.title.strip(),
                            question=item.question.strip(),
                            dependencies=list(item.dependencies),
                            expected_evidence=item.expected_evidence.strip(),
                            assigned_role="researcher",
                        )
                    )
                critic_model = PlannedTask(
                    id=critic_row.id,
                    task_type="critic",
                    title=critic_row.title,
                    question=critic_row.question,
                    dependencies=list(critic_row.dependencies),
                    expected_evidence=str(
                        (critic_row.input_json or {}).get("expected_evidence")
                        or "unsupported claims and gaps"
                    ),
                    assigned_role="critic",
                )
                synthesis_model = PlannedTask(
                    id=synthesis_row.id,
                    task_type="synthesis",
                    title=synthesis_row.title,
                    question=synthesis_row.question,
                    dependencies=list(synthesis_row.dependencies),
                    expected_evidence=str(
                        (synthesis_row.input_json or {}).get("expected_evidence")
                        or "a cited report"
                    ),
                    assigned_role="synthesizer",
                )
                validated = validate_human_plan(
                    research_models,
                    critic=critic_model,
                    synthesis=synthesis_model,
                )
                validated_research = [t for t in validated if t.task_type == "research"]
                validated_critic = next(t for t in validated if t.task_type == "critic")

                existing_research = {t.id: t for t in tasks if t.task_type == "research"}
                kept_ids = {t.id for t in validated_research}
                added_ids: list[str] = []
                removed_ids: list[str] = []
                modified: list[dict[str, object]] = []

                for old_id, old_row in existing_research.items():
                    if old_id not in kept_ids:
                        removed_ids.append(old_id)
                        await self.session.delete(old_row)
                await self.session.flush()

                updated_research_rows: list[ResearchTask] = []
                for index, item in enumerate(validated_research):
                    status = "ready" if not item.dependencies else "queued"
                    existing_row = existing_research.get(item.id)
                    if existing_row is not None:
                        before = {
                            "title": existing_row.title,
                            "question": existing_row.question,
                            "dependencies": list(existing_row.dependencies),
                        }
                        after = {
                            "title": item.title,
                            "question": item.question,
                            "dependencies": list(item.dependencies),
                        }
                        if before != after:
                            modified.append({"taskId": item.id, "before": before, "after": after})
                        existing_row.title = item.title
                        existing_row.question = item.question
                        existing_row.dependencies = list(item.dependencies)
                        existing_row.status = status
                        existing_row.input_json = {
                            "question": item.question,
                            "dependencies": list(item.dependencies),
                            "expected_evidence": item.expected_evidence,
                        }
                        existing_row.version += 1
                        updated_research_rows.append(existing_row)
                    else:
                        added_ids.append(item.id)
                        new_row = ResearchTask(
                            id=item.id,
                            run_id=run_id,
                            task_type="research",
                            title=item.title,
                            question=item.question,
                            dependencies=list(item.dependencies),
                            status=status,
                            attempt_count=0,
                            max_attempts=2,
                            assigned_worker="researcher",
                            input_json={
                                "question": item.question,
                                "dependencies": list(item.dependencies),
                                "expected_evidence": item.expected_evidence,
                            },
                            created_at=now + timedelta(microseconds=index),
                            version=1,
                        )
                        self.session.add(new_row)
                        updated_research_rows.append(new_row)

                critic_row.dependencies = list(validated_critic.dependencies)
                critic_row.input_json = {
                    "question": critic_row.question,
                    "dependencies": list(validated_critic.dependencies),
                    "expected_evidence": critic_model.expected_evidence,
                }
                critic_row.version += 1
                await self.session.flush()
                plan_diff = {"added": added_ids, "removed": removed_ids, "modified": modified}
                final_tasks = [*updated_research_rows, critic_row, synthesis_row]
            else:
                for task in tasks:
                    if task.task_type == "research" and not task.dependencies:
                        task.status = "ready"
                        task.version += 1
                final_tasks = tasks

            effective_snapshot = compute_plan_snapshot(final_tasks)
            config = dict(run.configuration)
            if allowed_domains is not None:
                if allowed_domains:
                    config["allowedDomains"] = list(allowed_domains)
                else:
                    config.pop("allowedDomains", None)
                    config.pop("allowed_domains", None)
            if blocked_domains is not None:
                if blocked_domains:
                    config["blockedDomains"] = list(blocked_domains)
                else:
                    config.pop("blockedDomains", None)
                    config.pop("blocked_domains", None)
            if seed_urls is not None:
                if seed_urls:
                    config["seedUrls"] = list(seed_urls)
                else:
                    config.pop("seedUrls", None)
                    config.pop("seed_urls", None)
            if seed_documents is not None:
                stored_docs = config.get("seedDocuments")
                if not isinstance(stored_docs, list):
                    stored_docs = config.get("seed_documents")
                stored_by_id = {
                    str(item.get("id")): item
                    for item in stored_docs
                    if isinstance(item, dict) and item.get("id")
                } if isinstance(stored_docs, list) else {}
                merged_docs: list[dict[str, object]] = []
                for item in seed_documents:
                    payload = item.model_dump(by_alias=True, exclude_none=True)
                    if not str(payload.get("text") or "").strip():
                        previous = stored_by_id.get(item.id)
                        previous_text = (
                            str(previous.get("text") or "")
                            if isinstance(previous, dict)
                            else ""
                        )
                        if not previous_text.strip():
                            raise TransitionConflict(
                                run_id,
                                "Seed document text is missing for a retained upload.",
                            )
                        payload["text"] = previous_text
                        if isinstance(previous, dict):
                            for key in ("filename", "mediaType", "charCount", "pageCount", "title"):
                                if key not in payload and previous.get(key) is not None:
                                    payload[key] = previous[key]
                    merged_docs.append(payload)
                if len(merged_docs) > MAX_SEED_DOCUMENTS:
                    raise TransitionConflict(
                        run_id,
                        f"at most {MAX_SEED_DOCUMENTS} seed documents are allowed",
                    )
                if merged_docs:
                    config["seedDocuments"] = merged_docs
                else:
                    config.pop("seedDocuments", None)
                    config.pop("seed_documents", None)
            config.pop("planFeedback", None)
            run.configuration = config

            approval.status = "approved"
            approval.reviewer_instruction = note
            approval.plan_snapshot_hash = effective_snapshot.digest
            approval.decision_payload_json = {
                "preDecisionPlanHash": pre_hash,
                "effectivePlanHash": effective_snapshot.digest,
                "diff": plan_diff,
                "allowedDomains": config.get("allowedDomains", []),
                "blockedDomains": config.get("blockedDomains", []),
                "seedUrls": config.get("seedUrls", []),
                "seedDocumentIds": [
                    str(item.get("id"))
                    for item in config.get("seedDocuments", [])
                    if isinstance(item, dict) and item.get("id")
                ],
            }
            approval.resolved_at = now

            new_status = transition(run.status, RunEvent.APPROVE_PLAN)
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.started_at = run.started_at or now
            run.version += 1
            run.updated_at = now
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.APPROVE_PLAN.value,
                payload={
                    "from": RunStatus.WAITING_PLAN_APPROVAL.value,
                    "to": new_status.value,
                    "plan_snapshot_hash": effective_snapshot.digest,
                    "diff": plan_diff,
                },
                timestamp=now,
            )
        return run

    async def replan_run(
        self,
        run_id: uuid.UUID,
        note: str,
        *,
        expected_snapshot_hash: str | None = None,
    ) -> ResearchRun:
        """Discard unexecuted planned tasks and return to PLANNING with human feedback."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.WAITING_PLAN_APPROVAL.value:
                raise TransitionConflict(run_id)
            prior_replans = int(
                (
                    await self.session.scalar(
                        select(func.count())
                        .select_from(Approval)
                        .where(
                            Approval.run_id == run_id,
                            Approval.gate_type == "plan",
                            Approval.status == "revised",
                        )
                    )
                )
                or 0
            )
            if prior_replans >= REPLAN_CAP:
                raise TransitionConflict(
                    run_id,
                    f"This run already reached the maximum of {REPLAN_CAP} plan revisions.",
                )
            approval = await self.session.scalar(
                select(Approval)
                .where(
                    Approval.run_id == run_id,
                    Approval.gate_type == "plan",
                    Approval.status == "pending",
                )
                .with_for_update()
            )
            if approval is None:
                raise TransitionConflict(run_id)
            tasks = list(
                (
                    await self.session.scalars(
                        select(ResearchTask)
                        .where(ResearchTask.run_id == run_id)
                        .with_for_update()
                    )
                ).all()
            )
            if approval.plan_snapshot_hash is not None:
                if (
                    expected_snapshot_hash is not None
                    and expected_snapshot_hash != approval.plan_snapshot_hash
                ):
                    raise SnapshotMismatch(
                        run_id,
                        "Plan snapshot hash does not match the current plan.",
                    )
                current_snapshot = compute_plan_snapshot(tasks)
                if current_snapshot.digest != approval.plan_snapshot_hash:
                    raise SnapshotMismatch(
                        run_id,
                        "Plan changed after the plan approval gate opened.",
                    )
            elif expected_snapshot_hash is not None:
                raise SnapshotMismatch(
                    run_id,
                    "Pending plan approval is not bound to a plan snapshot.",
                )

            for task in tasks:
                await self.session.delete(task)
            await self.session.flush()

            now = _now()
            approval.status = "revised"
            approval.reviewer_instruction = note
            approval.decision_payload_json = {
                "feedback": note,
                "preDecisionPlanHash": approval.plan_snapshot_hash,
            }
            approval.resolved_at = now

            config = dict(run.configuration)
            config["planFeedback"] = note
            run.configuration = config

            new_status = transition(run.status, RunEvent.REPLAN)
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.version += 1
            run.updated_at = now
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.REPLAN.value,
                payload={
                    "from": RunStatus.WAITING_PLAN_APPROVAL.value,
                    "to": new_status.value,
                    "feedback": note,
                },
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
            run = await self._lock_run(run_id)
            if run.status != RunStatus.RUNNING.value:
                return None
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

    async def claim_critic_task(
        self,
        run_id: uuid.UUID,
        *,
        now: datetime,
        lease: timedelta,
    ) -> ResearchTask | None:
        """Compare-and-set the critic task to running while the run is RUNNING."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.RUNNING.value:
                return None
            task = await self.session.get(ResearchTask, ("critic", run_id), with_for_update=True)
            if task is None:
                task = await self.session.scalar(
                    select(ResearchTask)
                    .where(ResearchTask.run_id == run_id, ResearchTask.task_type == "critic")
                    .limit(1)
                    .with_for_update()
                )
            if task is None or task.task_type != "critic":
                return None
            lease_open = task.lease_expires_at is not None and task.lease_expires_at > now
            if task.status == "running" and lease_open:
                return None
            if task.status not in {"queued", "ready", "running"}:
                return None
            task.status = "running"
            task.attempt_count += 1
            task.lease_expires_at = now + lease
            if task.started_at is None:
                task.started_at = now
            task.version += 1
        return task

    async def release_critic_task(
        self,
        run_id: uuid.UUID,
        task_id: str = "critic",
        *,
        expected_attempt: int | None = None,
        expected_version: int | None = None,
    ) -> None:
        """Return a claimed critic task to queued (e.g. when requesting a revision)."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.RUNNING.value:
                return
            task = await self.session.get(ResearchTask, (task_id, run_id), with_for_update=True)
            if task is None or task.status != "running":
                return
            if expected_attempt is not None and task.attempt_count != expected_attempt:
                return
            if expected_version is not None and task.version != expected_version:
                return
            task.status = "queued"
            task.lease_expires_at = None
            task.version += 1

    async def refresh_lease(
        self,
        run_id: uuid.UUID,
        task_id: str,
        *,
        now: datetime,
        lease: timedelta,
        expected_attempt: int | None = None,
        expected_version: int | None = None,
    ) -> None:
        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.RUNNING.value:
                return
            task = await self.session.get(ResearchTask, (task_id, run_id), with_for_update=True)
            if task is None or task.status != "running":
                return
            if expected_attempt is not None and task.attempt_count != expected_attempt:
                return
            if expected_version is not None and task.version != expected_version:
                return
            task.lease_expires_at = now + lease

    async def set_counters(self, run_id: uuid.UUID, *, iterations: int, tool_calls: int) -> None:
        async with self.session.begin():
            run = await self._lock_run(run_id)
            run.iteration_count = iterations
            run.tool_call_count = tool_calls
            run.updated_at = _now()

    async def add_usage(
        self,
        run_id: uuid.UUID,
        *,
        tokens: int,
        cost_estimate: Decimal,
    ) -> None:
        if tokens <= 0 and cost_estimate <= 0:
            return
        async with self.session.begin():
            run = await self._lock_run(run_id)
            run.token_count = (run.token_count or 0) + max(0, tokens)
            run.cost_estimate = (run.cost_estimate or Decimal("0")) + cost_estimate
            run.updated_at = _now()

    async def fail_task(
        self,
        run_id: uuid.UUID,
        task_id: str,
        error: dict[str, object],
        *,
        expected_attempt: int | None = None,
        expected_version: int | None = None,
    ) -> None:
        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.RUNNING.value:
                raise TransitionConflict(
                    run_id,
                    f"Cannot fail task {task_id} while run is {run.status}.",
                )
            task = await self.session.get(ResearchTask, (task_id, run_id), with_for_update=True)
            if task is None:
                return
            if task.status != "running":
                raise TransitionConflict(
                    run_id,
                    f"Task {task_id} is not running (status={task.status}).",
                )
            if expected_attempt is not None and task.attempt_count != expected_attempt:
                raise TransitionConflict(
                    run_id,
                    f"Task {task_id} attempt mismatch (expected {expected_attempt}, current {task.attempt_count}).",
                )
            if expected_version is not None and task.version != expected_version:
                raise TransitionConflict(
                    run_id,
                    f"Task {task_id} version mismatch (expected {expected_version}, current {task.version}).",
                )
            now = _now()
            task.status = "failed"
            task.error_json = error
            task.completed_at = now
            task.lease_expires_at = None
            task.version += 1

    async def set_evidence_support(self, evidence_id: uuid.UUID, support_status: str) -> None:
        async with self.session.begin():
            row = await self.session.get(Evidence, evidence_id, with_for_update=True)
            if row is None:
                return
            run = await self._lock_run(row.run_id)
            if run.status != RunStatus.RUNNING.value:
                raise TransitionConflict(
                    row.run_id,
                    f"Cannot update evidence support while run is {run.status}.",
                )
            row.support_status = support_status

    async def list_approvals(self, run_id: uuid.UUID) -> list[Approval]:
        rows = await self.session.scalars(
            select(Approval)
            .where(Approval.run_id == run_id)
            .order_by(Approval.created_at.asc(), Approval.id.asc())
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
            sources = list(
                (
                    await self.session.scalars(
                        select(Source)
                        .where(Source.run_id == run_id)
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )
            evidence = list(
                (
                    await self.session.scalars(
                        select(Evidence)
                        .where(Evidence.run_id == run_id)
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )
            critic = await self._critic_in_tx(run_id, tasks)
            snapshot = compute_evidence_snapshot(sources, evidence, critic)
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
                    gate_type="evidence",
                    status="pending",
                    reviewer_instruction="",
                    evidence_snapshot_hash=snapshot.digest,
                    snapshot_source_ids=snapshot.source_ids,
                    snapshot_evidence_ids=snapshot.evidence_ids,
                    created_at=now,
                )
            )
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.SUBMIT_FOR_APPROVAL.value,
                payload={
                    "from": RunStatus.RUNNING.value,
                    "to": new_status.value,
                    "snapshot_hash": snapshot.digest,
                },
                timestamp=now,
            )
        return run

    async def approve_run(
        self,
        run_id: uuid.UUID,
        note: str,
        *,
        expected_snapshot_hash: str | None = None,
        excluded_source_ids: Sequence[str] = (),
        excluded_evidence_ids: Sequence[str] = (),
    ) -> ResearchRun:
        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.WAITING_APPROVAL.value:
                raise TransitionConflict(run_id)
            approval = await self.session.scalar(
                select(Approval)
                .where(
                    Approval.run_id == run_id,
                    Approval.gate_type == "evidence",
                    Approval.status == "pending",
                )
                .with_for_update()
            )
            if approval is None:
                raise TransitionConflict(run_id)
            sources = list(
                (
                    await self.session.scalars(
                        select(Source)
                        .where(Source.run_id == run_id)
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )
            evidence = list(
                (
                    await self.session.scalars(
                        select(Evidence)
                        .where(Evidence.run_id == run_id)
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )
            critic = await self._critic_in_tx(run_id)
            if approval.evidence_snapshot_hash is not None:
                if (
                    expected_snapshot_hash is not None
                    and expected_snapshot_hash != approval.evidence_snapshot_hash
                ):
                    raise SnapshotMismatch(
                        run_id,
                        "Approval snapshot hash does not match the current evidence snapshot.",
                    )
                current = compute_evidence_snapshot(sources, evidence, critic)
                if current.digest != approval.evidence_snapshot_hash:
                    raise SnapshotMismatch(
                        run_id,
                        "Evidence snapshot changed after the approval gate opened.",
                    )
            elif expected_snapshot_hash is not None:
                raise SnapshotMismatch(
                    run_id,
                    "Pending approval is not bound to an evidence snapshot.",
                )

            known_source_ids = {str(item.id) for item in sources}
            known_evidence_ids = {str(item.id) for item in evidence}

            excluded_source_set: set[str] = set()
            for raw_id in excluded_source_ids:
                source_id = raw_id.strip() if isinstance(raw_id, str) else ""
                if not source_id or source_id not in known_source_ids:
                    raise InvalidApprovalDecision(
                        f"Unknown source ID in excludedSourceIds: {raw_id}"
                    )
                excluded_source_set.add(source_id)

            requested_excluded_evidence: set[str] = set()
            for raw_id in excluded_evidence_ids:
                evidence_id = raw_id.strip() if isinstance(raw_id, str) else ""
                if not evidence_id or evidence_id not in known_evidence_ids:
                    raise InvalidApprovalDecision(
                        f"Unknown evidence ID in excludedEvidenceIds: {raw_id}"
                    )
                requested_excluded_evidence.add(evidence_id)

            cascaded_evidence_ids = {
                str(item.id)
                for item in evidence
                if str(item.source_id) in excluded_source_set
            }
            effective_excluded_evidence = requested_excluded_evidence | cascaded_evidence_ids

            included_sources = [
                item for item in sources if str(item.id) not in excluded_source_set
            ]
            included_evidence = [
                item for item in evidence if str(item.id) not in effective_excluded_evidence
            ]
            if sources and not included_sources:
                raise InvalidApprovalDecision(
                    "Cannot exclude all sources before synthesis."
                )
            if evidence and not included_evidence:
                raise InvalidApprovalDecision(
                    "Cannot exclude all evidence passages before synthesis."
                )

            pre_hash = approval.evidence_snapshot_hash
            has_exclusions = bool(excluded_source_set or effective_excluded_evidence)
            if has_exclusions:
                effective_snapshot = compute_evidence_snapshot(
                    included_sources, included_evidence, critic
                )
                approval.evidence_snapshot_hash = effective_snapshot.digest
                approval.snapshot_source_ids = effective_snapshot.source_ids
                approval.snapshot_evidence_ids = effective_snapshot.evidence_ids
                effective_hash: str | None = effective_snapshot.digest
            else:
                effective_hash = pre_hash

            now = _now()
            approval.status = "approved"
            approval.reviewer_instruction = note
            approval.decision_payload_json = {
                "preDecisionSnapshotHash": pre_hash,
                "effectiveSnapshotHash": effective_hash,
                "excludedSourceIds": sorted(excluded_source_set),
                "excludedEvidenceIds": sorted(effective_excluded_evidence),
                "synthesisInstruction": note,
            }
            approval.resolved_at = now
            new_status = transition(run.status, RunEvent.APPROVE)
            run.status = new_status.value
            run.current_phase = frontend_status(new_status).phase
            run.version += 1
            run.updated_at = now
            payload: dict[str, object] = {
                "from": RunStatus.WAITING_APPROVAL.value,
                "to": new_status.value,
            }
            if approval.evidence_snapshot_hash is not None:
                payload["snapshot_hash"] = approval.evidence_snapshot_hash
            if pre_hash is not None and pre_hash != approval.evidence_snapshot_hash:
                payload["pre_decision_snapshot_hash"] = pre_hash
            if excluded_source_set:
                payload["excluded_source_ids"] = sorted(excluded_source_set)
            if effective_excluded_evidence:
                payload["excluded_evidence_ids"] = sorted(effective_excluded_evidence)
            await self._append_event(
                run_id=run_id,
                event_type=RunEvent.APPROVE.value,
                payload=payload,
                timestamp=now,
            )
        return run

    async def revise_run(
        self,
        run_id: uuid.UUID,
        note: str,
        *,
        expected_snapshot_hash: str | None = None,
        target_task_ids: Sequence[str] = (),
    ) -> ResearchRun:
        """One human revision. A second revise on this run conflicts."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status != RunStatus.WAITING_APPROVAL.value:
                raise TransitionConflict(run_id)
            already = await self.session.scalar(
                select(Approval).where(
                    Approval.run_id == run_id,
                    Approval.gate_type == "evidence",
                    Approval.status == "revised",
                )
            )
            if already is not None:
                raise TransitionConflict(run_id, "This run was already revised.")
            approval = await self.session.scalar(
                select(Approval)
                .where(
                    Approval.run_id == run_id,
                    Approval.gate_type == "evidence",
                    Approval.status == "pending",
                )
                .with_for_update()
            )
            if approval is None:
                raise TransitionConflict(run_id)
            tasks = list(
                (
                    await self.session.scalars(
                        select(ResearchTask)
                        .where(ResearchTask.run_id == run_id)
                        .with_for_update()
                    )
                ).all()
            )
            critic = await self._critic_in_tx(run_id, tasks)
            if approval.evidence_snapshot_hash is not None:
                if (
                    expected_snapshot_hash is not None
                    and expected_snapshot_hash != approval.evidence_snapshot_hash
                ):
                    raise SnapshotMismatch(
                        run_id,
                        "Approval snapshot hash does not match the current evidence snapshot.",
                    )
                sources = list(
                    (
                        await self.session.scalars(
                            select(Source)
                            .where(Source.run_id == run_id)
                            .execution_options(populate_existing=True)
                        )
                    ).all()
                )
                evidence = list(
                    (
                        await self.session.scalars(
                            select(Evidence)
                            .where(Evidence.run_id == run_id)
                            .execution_options(populate_existing=True)
                        )
                    ).all()
                )
                current = compute_evidence_snapshot(sources, evidence, critic)
                if current.digest != approval.evidence_snapshot_hash:
                    raise SnapshotMismatch(
                        run_id,
                        "Evidence snapshot changed after the approval gate opened.",
                    )
            elif expected_snapshot_hash is not None:
                raise SnapshotMismatch(
                    run_id,
                    "Pending approval is not bound to an evidence snapshot.",
                )

            deduped_targets: list[str] = []
            seen_targets: set[str] = set()
            for raw_target in target_task_ids:
                tid = raw_target.strip() if isinstance(raw_target, str) else ""
                if not tid:
                    raise InvalidApprovalDecision("Target task ID cannot be empty.")
                if tid not in seen_targets:
                    seen_targets.add(tid)
                    deduped_targets.append(tid)

            if len(deduped_targets) > 3:
                raise InvalidApprovalDecision(
                    "At most 3 research tasks can be targeted for revision."
                )

            by_id = {task.id: task for task in tasks}
            for tid in deduped_targets:
                target_task = by_id.get(tid)
                if target_task is None or target_task.task_type != "research":
                    raise InvalidApprovalDecision(
                        f"Target task '{tid}' is not a valid research task on this run."
                    )

            now = _now()
            created_task_ids: list[str] = []
            if deduped_targets:
                taken = {task.id for task in tasks}
                for index, tid in enumerate(deduped_targets):
                    target_task = by_id[tid]
                    rev_id = _unique_revision_task_id(tid, taken)
                    taken.add(rev_id)
                    created_task_ids.append(rev_id)
                    self.session.add(
                        ResearchTask(
                            id=rev_id,
                            run_id=run_id,
                            task_type="research",
                            title=f"Revise: {target_task.title}",
                            question=note,
                            dependencies=[tid],
                            status="ready",
                            attempt_count=0,
                            max_attempts=2,
                            assigned_worker="researcher",
                            input_json={
                                "question": note,
                                "dependencies": [tid],
                                "target_task_id": tid,
                            },
                            created_at=now + timedelta(microseconds=index),
                            version=1,
                        )
                    )
            else:
                task_id, parent_id = _revision_slot(tasks)
                created_task_ids.append(task_id)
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

            if critic is not None:
                updated_deps = list(critic.dependencies)
                for rev_id in created_task_ids:
                    if rev_id not in updated_deps:
                        updated_deps.append(rev_id)
                critic.dependencies = updated_deps
                _reset_task(critic, status="queued", clear_output=True)

            approval.status = "revised"
            approval.reviewer_instruction = note
            approval.decision_payload_json = {
                "preDecisionSnapshotHash": approval.evidence_snapshot_hash,
                "targetTaskIds": deduped_targets,
                "createdTaskIds": created_task_ids,
                "note": note,
            }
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
                    "task_id": created_task_ids[0],
                    "task_ids": created_task_ids,
                    "target_task_ids": deduped_targets,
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
                task.version += 1
        return run

    async def resume_run(self, run_id: uuid.UUID) -> ResearchRun:
        """Continue scheduling. Completed tasks and stored evidence are preserved."""

        async with self.session.begin():
            run = await self._lock_run(run_id)
            if run.status == RunStatus.FAILED.value:
                return await self._resume_failed(run)
            return await self._apply_control_locked(run, RunEvent.RESUME, "run.resumed")

    async def _resume_failed(self, run: ResearchRun) -> ResearchRun:
        run_id = run.id
        now = _now()
        tasks = list(
            (
                await self.session.scalars(
                    select(ResearchTask)
                    .where(ResearchTask.run_id == run_id)
                    .order_by(ResearchTask.created_at.asc(), ResearchTask.id.asc())
                    .with_for_update()
                )
            ).all()
        )
        approvals = list(
            (
                await self.session.scalars(
                    select(Approval)
                    .where(Approval.run_id == run_id)
                    .order_by(Approval.created_at.asc(), Approval.id.asc())
                    .with_for_update()
                )
            ).all()
        )
        evidence_approvals = [item for item in approvals if item.gate_type == "evidence"]
        latest_evidence_approval = evidence_approvals[-1] if evidence_approvals else None
        pending_approval = next((item for item in approvals if item.status == "pending"), None)
        research_tasks = [task for task in tasks if task.task_type == "research"]
        critic_task = next((task for task in tasks if task.task_type == "critic"), None)
        synthesis_task = next((task for task in tasks if task.task_type == "synthesis"), None)
        reset_task_ids: list[str] = []

        if not tasks:
            target = RunStatus.CREATED
        elif pending_approval is not None and pending_approval.gate_type == "plan":
            target = RunStatus.WAITING_PLAN_APPROVAL
        elif latest_evidence_approval is not None and latest_evidence_approval.status == "approved":
            target = RunStatus.SYNTHESIZING
            if synthesis_task is not None and synthesis_task.status != "completed":
                _reset_task(synthesis_task, status="queued")
                reset_task_ids.append(synthesis_task.id)
        elif (
            pending_approval is not None
            and pending_approval.gate_type == "evidence"
            and _ready_for_gate(tasks)
        ):
            target = RunStatus.WAITING_APPROVAL
        else:
            target = RunStatus.RUNNING
            by_id = {task.id: task for task in tasks}
            retried_research = False
            for task in research_tasks:
                if task.status == "running":
                    if task.output_json:
                        task.status = "completed"
                        task.completed_at = task.completed_at or now
                        task.lease_expires_at = None
                        task.version += 1
                    else:
                        task.status = _ready_or_queued(task, by_id)
                        task.lease_expires_at = None
                        task.version += 1
                        reset_task_ids.append(task.id)
            for task in research_tasks:
                if task.status == "failed":
                    _reset_task(task, status=_ready_or_queued(task, by_id))
                    reset_task_ids.append(task.id)
                    retried_research = True
            for task in research_tasks:
                if task.status == "queued" and _deps_completed(task, by_id):
                    task.status = "ready"
            if reset_task_ids:
                stale_calls = list(
                    (
                        await self.session.scalars(
                            select(ToolCall)
                            .where(
                                ToolCall.run_id == run_id,
                                ToolCall.task_id.in_(reset_task_ids),
                                ToolCall.status == "started",
                            )
                            .with_for_update()
                        )
                    ).all()
                )
                expired_at = now - timedelta(seconds=61)
                for call in stale_calls:
                    call.created_at = expired_at
            if critic_task is not None and (
                critic_task.status in {"failed", "running"} or retried_research
            ):
                _reset_task(critic_task, status="queued", clear_output=True)
                reset_task_ids.append(critic_task.id)
            if synthesis_task is not None and synthesis_task.status in {"failed", "running"}:
                _reset_task(synthesis_task, status="queued")
                reset_task_ids.append(synthesis_task.id)

        try:
            new_status = transition_failed_resume(run.status, target)
        except InvalidTransition as exc:
            raise TransitionConflict(run_id, str(exc)) from exc

        previous = run.status
        run.status = new_status.value
        run.current_phase = frontend_status(new_status).phase
        run.error_summary = None
        run.completed_at = None
        if run.started_at is not None and (now - run.started_at) >= WALL_CLOCK:
            run.started_at = now
        run.version += 1
        run.updated_at = now
        await self._append_event(
            run_id=run_id,
            event_type="run.resumed",
            payload={
                "from": previous,
                "to": new_status.value,
                "event": RunEvent.RESUME.value,
                "resumed_from_failure": True,
                "reset_tasks": reset_task_ids,
            },
            timestamp=now,
        )
        return run

    async def cancel_run(self, run_id: uuid.UUID) -> ResearchRun:
        async with self.session.begin():
            run = await self._apply_control(run_id, RunEvent.CANCEL, "run.cancelled")
            run.completed_at = run.completed_at or _now()
        return run

    async def _apply_control(self, run_id: uuid.UUID, event: RunEvent, event_type: str) -> ResearchRun:
        run = await self._lock_run(run_id)
        return await self._apply_control_locked(run, event, event_type)

    async def _apply_control_locked(
        self, run: ResearchRun, event: RunEvent, event_type: str
    ) -> ResearchRun:
        try:
            new_status = transition(run.status, event)
        except InvalidTransition as exc:
            raise TransitionConflict(run.id, str(exc)) from exc
        now = _now()
        previous = run.status
        run.status = new_status.value
        run.current_phase = frontend_status(new_status).phase
        run.version += 1
        run.updated_at = now
        await self._append_event(
            run_id=run.id,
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

    async def get_active_share_link(self, run_id: uuid.UUID) -> ReportShareLink | None:
        return await self.session.scalar(
            select(ReportShareLink)
            .where(
                ReportShareLink.run_id == run_id,
                ReportShareLink.revoked_at.is_(None),
            )
            .order_by(ReportShareLink.created_at.desc())
            .limit(1)
        )

    async def get_active_share_link_by_token(
        self, raw_token: str
    ) -> ReportShareLink | None:
        cleaned = raw_token.strip()
        if not cleaned or len(cleaned) > 128:
            return None
        token_hash = hash_token(cleaned)
        row = await self.session.scalar(
            select(ReportShareLink).where(
                ReportShareLink.token_hash == token_hash,
                ReportShareLink.revoked_at.is_(None),
            )
        )
        if row is None or not hmac.compare_digest(row.token, cleaned):
            return None
        return row

    async def create_or_get_share_link(
        self,
        run_id: uuid.UUID,
        report_id: uuid.UUID,
        *,
        created_by_user_id: uuid.UUID | None,
        rotate: bool = False,
    ) -> tuple[ReportShareLink, bool]:
        if self.session.in_transaction():
            await self.session.commit()
        async with self.session.begin():
            await self._lock_run(run_id)
            existing = await self.session.scalar(
                select(ReportShareLink).where(
                    ReportShareLink.run_id == run_id,
                    ReportShareLink.revoked_at.is_(None),
                )
            )
            if existing is not None and not rotate:
                return existing, False
            now = _now()
            if existing is not None:
                existing.revoked_at = now
                existing.revoked_by_user_id = created_by_user_id
                await self.session.flush()
            raw_token = generate_opaque_token()
            link = ReportShareLink(
                id=uuid.uuid4(),
                run_id=run_id,
                report_id=report_id,
                created_by_user_id=created_by_user_id,
                revoked_by_user_id=None,
                token=raw_token,
                token_hash=hash_token(raw_token),
                created_at=now,
                revoked_at=None,
            )
            self.session.add(link)
            await self.session.flush()
            return link, True

    async def revoke_share_link(
        self,
        run_id: uuid.UUID,
        *,
        revoked_by_user_id: uuid.UUID | None,
    ) -> ReportShareLink | None:
        if self.session.in_transaction():
            await self.session.commit()
        async with self.session.begin():
            await self._lock_run(run_id)
            existing = await self.session.scalar(
                select(ReportShareLink).where(
                    ReportShareLink.run_id == run_id,
                    ReportShareLink.revoked_at.is_(None),
                )
            )
            if existing is None:
                return None
            existing.revoked_at = _now()
            existing.revoked_by_user_id = revoked_by_user_id
            await self.session.flush()
            return existing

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
        if event_type in {
            "approve",
            "submit_for_approval",
            "approve_plan",
            "submit_plan_for_approval",
            "replan",
        }:
            emit("approval", run_id=str(run_id), task_id=task_id or "")
        return event
