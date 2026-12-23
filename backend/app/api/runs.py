"""Create and read runs. Planning happens in the worker, not here."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.auth.dependencies import authorize_run, require_user
from app.auth.sessions import (
    consume_sse_ticket,
    create_sse_ticket,
    resolve_session,
)
from app.billing.entitlements import (
    check_run_entitlement_preflight,
    create_run_with_entitlement,
)
from app.core.config import get_settings
from app.core.security import normalize_domains
from app.domain.follow_up import build_follow_up_context
from app.domain.graph_validation import InvalidPlan
from app.domain.run_list_query import (
    InvalidRunListFilter,
    backend_statuses_for_filter,
    normalize_run_list_model,
    normalize_run_list_query,
)
from app.domain.schemas import (
    CreateFollowUpRequest,
    CreateRunRequest,
    EditablePlanTask,
    RunConfig,
    SeedDocumentInput,
    parse_run_config,
)
from app.tools.seeds import MAX_SEED_UPLOAD_BYTES, SeedDocumentError, extract_uploaded_seed_document, normalize_seed_urls
from app.evaluation.runner import is_simulated_run
from app.events.sse import HEARTBEAT_SECONDS, frames
from app.guardrails.framing import sanitize_secondary_input
from app.guardrails.service import evaluate_run_prompt, record_secondary_input_rejection
from app.persistence.models import Report, ResearchRun, User
from app.persistence.repositories import (
    InvalidApprovalDecision,
    ResearchRepository,
    RunNotFound,
    TransitionConflict,
)
from app.persistence.session import get_sessionmaker
from app.presenters.frontend import (
    approval_payload,
    collected_evidence,
    collected_export_payload,
    collected_markdown,
    has_collected_data,
    plan_approval_payload,
    present_graph,
    present_report,
    present_run,
    present_share_status,
    present_trace,
    render_export_markdown,
)

router = APIRouter(prefix="/api")


class ApproveBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    note: str = Field(default="", max_length=2000)
    snapshot_hash: str | None = Field(
        default=None,
        alias="snapshotHash",
        min_length=1,
        max_length=128,
    )
    excluded_source_ids: list[str] = Field(
        default_factory=list,
        alias="excludedSourceIds",
    )
    excluded_evidence_ids: list[str] = Field(
        default_factory=list,
        alias="excludedEvidenceIds",
    )


class ReviseBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    note: str = Field(min_length=1, max_length=2000)
    target_task_ids: list[str] = Field(
        default_factory=list,
        alias="targetTaskIds",
    )
    snapshot_hash: str | None = Field(
        default=None,
        alias="snapshotHash",
        min_length=1,
        max_length=128,
    )


class ApprovePlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    note: str = Field(default="", max_length=2000)
    plan_snapshot_hash: str | None = Field(
        default=None,
        alias="planSnapshotHash",
        min_length=1,
        max_length=128,
    )
    tasks: list[EditablePlanTask] | None = None
    allowed_domains: list[str] | None = Field(default=None, alias="allowedDomains")
    blocked_domains: list[str] | None = Field(default=None, alias="blockedDomains")
    seed_urls: list[str] | None = Field(default=None, alias="seedUrls")
    seed_documents: list[SeedDocumentInput] | None = Field(default=None, alias="seedDocuments")


class ReplanBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    note: str = Field(min_length=1, max_length=2000)
    plan_snapshot_hash: str | None = Field(
        default=None,
        alias="planSnapshotHash",
        min_length=1,
        max_length=128,
    )


class CreateShareBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    rotate: bool = False


async def get_session() -> AsyncSession:
    maker = get_sessionmaker()
    async with maker() as session:
        yield session


def _parse_run_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ApiError(404, "not_found", "Run not found.") from exc


def _encode_cursor(created_at: datetime, run_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{run_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(value: str) -> tuple[datetime, uuid.UUID]:
    try:
        decoded = base64.urlsafe_b64decode(value.encode()).decode()
        stamp, run_id = decoded.rsplit("|", 1)
        return datetime.fromisoformat(stamp), uuid.UUID(run_id)
    except (ValueError, UnicodeError) as exc:
        raise ApiError(422, "validation_error", "cursor is invalid.") from exc


async def _require_run_access(parsed: uuid.UUID, user: User) -> ResearchRun:
    maker = get_sessionmaker()
    async with maker() as check_session:
        try:
            run = await ResearchRepository(check_session).get_run(parsed)
        except RunNotFound as exc:
            raise ApiError(404, "not_found", "Run not found.") from exc
    return authorize_run(run, user)


async def _guard_secondary_input(
    value: str,
    *,
    field_name: str,
    user: User,
) -> str:
    try:
        return sanitize_secondary_input(value, field_name=field_name)
    except ApiError as exc:
        if exc.code == "prompt_rejected":
            await record_secondary_input_rejection(
                value,
                field_name=field_name,
                user=user,
                settings=get_settings(),
                persist_audit=True,
            )
        raise


@router.post("/runs/seed-documents/extract")
async def extract_seed_document(
    user: Annotated[User, Depends(require_user)],
    file: Annotated[UploadFile, File()],
) -> dict[str, object]:
    del user
    filename = file.filename or "upload"
    media_type = file.content_type or "application/octet-stream"
    data = await file.read(MAX_SEED_UPLOAD_BYTES + 1)
    try:
        return extract_uploaded_seed_document(
            filename=filename,
            media_type=media_type,
            data=data,
        )
    except SeedDocumentError as exc:
        raise ApiError(422, "validation_error", str(exc)) from exc


async def _resolve_parent_follow_up(
    *,
    parent_run_id_raw: str,
    user: User,
    config: RunConfig,
    include_parent_sources: bool,
) -> tuple[ResearchRun, dict[str, object]]:
    parsed_parent = _parse_run_id(parent_run_id_raw)
    parent_run = await _require_run_access(parsed_parent, user)
    if parent_run.status != "COMPLETED" or parent_run.final_report_id is None:
        raise ApiError(
            409,
            "parent_not_completed",
            "Follow-up runs can only be created from a completed run with a report.",
        )
    maker = get_sessionmaker()
    async with maker() as parent_session:
        repo = ResearchRepository(parent_session)
        parent_report = await parent_session.get(Report, parent_run.final_report_id)
        if parent_report is None:
            raise ApiError(
                409,
                "parent_not_completed",
                "Follow-up runs can only be created from a completed run with a report.",
            )
        approved = await repo.get_approved_approval(parent_run.id)
        tasks = await repo.list_tasks(parent_run.id)
        if approved is not None and approved.snapshot_source_ids is not None:
            sources = await repo.list_sources_by_ids(parent_run.id, approved.snapshot_source_ids)
        else:
            sources = await repo.list_sources(parent_run.id)
        if approved is not None and approved.snapshot_evidence_ids is not None:
            evidence = await repo.list_evidence_by_ids(parent_run.id, approved.snapshot_evidence_ids)
        else:
            evidence = await repo.list_evidence(parent_run.id)
        context = build_follow_up_context(
            parent_run,
            parent_report,
            tasks=tasks,
            sources=sources,
            evidence=evidence,
            approved=approved,
            include_parent_sources=include_parent_sources,
            allowed_domains=config.allowed_domains or (),
            blocked_domains=config.blocked_domains or (),
        )
    return parent_run, context


async def _create_run_impl(
    *,
    session: AsyncSession,
    user: User,
    raw_question: str,
    run_config: RunConfig,
    parent_run_id_raw: str | None = None,
    include_parent_sources: bool = False,
) -> JSONResponse:
    settings = get_settings()
    parent_run: ResearchRun | None = None
    follow_up_context: dict[str, object] | None = None
    if parent_run_id_raw is not None:
        parent_run, follow_up_context = await _resolve_parent_follow_up(
            parent_run_id_raw=parent_run_id_raw,
            user=user,
            config=run_config,
            include_parent_sources=include_parent_sources,
        )

    async def _preflight_billing() -> None:
        await check_run_entitlement_preflight(
            session,
            user=user,
            config=run_config,
            settings=settings,
        )

    question = await evaluate_run_prompt(
        raw_question,
        user=user,
        settings=settings,
        persist_audit=True,
        pre_llm_check=_preflight_billing,
    )
    config = run_config.model_dump(by_alias=True, exclude_none=True)
    if run_config.synthesis_guidance:
        safe_guidance = await _guard_secondary_input(
            run_config.synthesis_guidance,
            field_name="synthesis guidance",
            user=user,
        )
        if safe_guidance:
            config["synthesisGuidance"] = safe_guidance
        else:
            config.pop("synthesisGuidance", None)
    if follow_up_context is not None:
        config["followUpContext"] = follow_up_context
    run = await create_run_with_entitlement(
        session,
        user=user,
        question=question,
        config=run_config,
        configuration=config,
        llm_model=run_config.model,
        parent_run_id=parent_run.id if parent_run is not None else None,
        settings=settings,
    )
    payload = present_run(
        run,
        source_count=0,
        demo_mode=settings.demo_mode,
        parent_run=parent_run,
        follow_ups=[],
    )
    return JSONResponse(status_code=201, content=payload)


@router.post("/runs")
async def create_run(
    body: CreateRunRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> JSONResponse:
    return await _create_run_impl(
        session=session,
        user=user,
        raw_question=body.question,
        run_config=body.config,
        parent_run_id_raw=body.parent_run_id,
        include_parent_sources=body.include_parent_sources,
    )


@router.post("/runs/{run_id}/follow-up")
async def create_follow_up_run(
    run_id: str,
    body: CreateFollowUpRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> JSONResponse:
    parsed_parent = _parse_run_id(run_id)
    parent_run = await _require_run_access(parsed_parent, user)
    if body.config is not None:
        effective_config = body.config
    else:
        raw_parent_config = dict(parent_run.configuration)
        if parent_run.llm_model and "model" not in raw_parent_config:
            raw_parent_config["model"] = parent_run.llm_model
        effective_config = parse_run_config(raw_parent_config)
    return await _create_run_impl(
        session=session,
        user=user,
        raw_question=body.question,
        run_config=effective_config,
        parent_run_id_raw=str(parent_run.id),
        include_parent_sources=body.include_parent_sources,
    )


@router.get("/runs")
async def list_runs(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
    mine: Annotated[bool, Query()] = False,
    q: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    model: Annotated[str | None, Query()] = None,
) -> dict[str, object]:
    before = _decode_cursor(cursor) if cursor else None
    try:
        query = normalize_run_list_query(q)
        statuses = backend_statuses_for_filter(status)
        model_filter = normalize_run_list_model(model)
    except InvalidRunListFilter as exc:
        raise ApiError(422, "validation_error", str(exc)) from exc
    repo = ResearchRepository(session)
    owner_filter = user.id if (user.role != "admin" or mine) else None
    rows = await repo.list_runs(
        limit=limit + 1,
        before=before,
        user_id=owner_filter,
        query=query,
        statuses=statuses,
        model=model_filter,
    )
    page = rows[:limit]
    lineage_owner = user.id if user.role != "admin" else None
    follow_up_counts = await repo.count_follow_ups_by_parent(
        [run.id for run in page], user_id=lineage_owner
    )
    demo_mode = get_settings().demo_mode
    runs = []
    for run in page:
        runs.append(
            present_run(
                run,
                source_count=await repo.count_sources(run.id),
                demo_mode=is_simulated_run(dict(run.configuration), server_demo_mode=demo_mode),
                follow_up_count=follow_up_counts.get(run.id, 0),
            )
        )
    next_cursor = None
    if len(rows) > limit and page:
        last = page[-1]
        next_cursor = _encode_cursor(last.created_at, last.id)
    return {"runs": runs, "nextCursor": next_cursor}


@router.get("/runs/summary")
async def runs_summary(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
    mine: Annotated[bool, Query()] = False,
) -> dict[str, object]:
    repo = ResearchRepository(session)
    owner_filter = user.id if (user.role != "admin" or mine) else None
    summary = await repo.get_runs_summary(user_id=owner_filter)
    demo_mode = get_settings().demo_mode
    pending_models = summary.pop("pendingRuns")
    pending_runs = [
        present_run(
            run,
            source_count=await repo.count_sources(run.id),
            demo_mode=is_simulated_run(dict(run.configuration), server_demo_mode=demo_mode),
        )
        for run in pending_models
    ]
    summary["pendingReviewRuns"] = pending_runs
    return summary


@router.get("/runs/{run_id}")
async def read_run(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    parsed = _parse_run_id(run_id)
    run = await _require_run_access(parsed, user)
    repo = ResearchRepository(session)
    return await _present_run_detail(repo, run, user=user)


@router.delete("/runs/{run_id}", status_code=204)
async def delete_run(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> Response:
    parsed = _parse_run_id(run_id)
    await _require_run_access(parsed, user)
    repo = ResearchRepository(session)
    try:
        await repo.delete_run(parsed)
    except RunNotFound as exc:
        raise ApiError(404, "not_found", "Run not found.") from exc
    except TransitionConflict as exc:
        raise ApiError(409, "invalid_transition", str(exc)) from exc
    return Response(status_code=204)


async def _control(session: AsyncSession, run_id: str, user: User, action) -> dict[str, object]:
    repo = ResearchRepository(session)
    parsed = _parse_run_id(run_id)
    await _require_run_access(parsed, user)
    try:
        run = await action(repo, parsed)
    except RunNotFound as exc:
        raise ApiError(404, "not_found", "Run not found.") from exc
    except TransitionConflict as exc:
        message = str(exc)
        if message.startswith("Run "):
            message = "That control is not allowed from the current status."
        raise ApiError(409, "invalid_transition", message) from exc
    return await _present_run_detail(repo, run, user=user)


@router.post("/runs/{run_id}/pause")
async def pause_run(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    return await _control(session, run_id, user, lambda repo, parsed: repo.pause_run(parsed))


@router.post("/runs/{run_id}/resume")
async def resume_run(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    return await _control(session, run_id, user, lambda repo, parsed: repo.resume_run(parsed))


@router.post("/runs/{run_id}/cancel")
async def cancel_run(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    return await _control(session, run_id, user, lambda repo, parsed: repo.cancel_run(parsed))


@router.post("/runs/{run_id}/approve")
async def approve_run(
    run_id: str,
    body: ApproveBody,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    safe_note = await _guard_secondary_input(body.note, field_name="approval note", user=user)
    return await _decide(
        session,
        run_id,
        user,
        note=safe_note,
        revise=False,
        snapshot_hash=body.snapshot_hash,
        excluded_source_ids=body.excluded_source_ids,
        excluded_evidence_ids=body.excluded_evidence_ids,
    )


@router.post("/runs/{run_id}/revise")
async def revise_run(
    run_id: str,
    body: ReviseBody,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    safe_note = await _guard_secondary_input(body.note, field_name="revision note", user=user)
    if not safe_note:
        raise ApiError(422, "validation_error", "Revision note cannot be empty.")
    return await _decide(
        session,
        run_id,
        user,
        note=safe_note,
        revise=True,
        snapshot_hash=body.snapshot_hash,
        target_task_ids=body.target_task_ids,
    )


@router.post("/runs/{run_id}/plan/approve")
async def approve_plan(
    run_id: str,
    body: ApprovePlanBody,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    repo = ResearchRepository(session)
    parsed = _parse_run_id(run_id)
    await _require_run_access(parsed, user)
    safe_note = await _guard_secondary_input(
        body.note, field_name="plan approval note", user=user
    )
    sanitized_tasks: list[EditablePlanTask] | None = None
    if body.tasks is not None:
        sanitized_tasks = []
        for task in body.tasks:
            safe_title = await _guard_secondary_input(
                task.title, field_name="task title", user=user
            )
            safe_question = await _guard_secondary_input(
                task.question, field_name="task question", user=user
            )
            if not safe_title or not safe_question:
                raise ApiError(422, "validation_error", "Edited task title and question cannot be empty.")
            sanitized_tasks.append(
                task.model_copy(update={"title": safe_title, "question": safe_question})
            )
    try:
        allowed = (
            normalize_domains(body.allowed_domains)
            if body.allowed_domains is not None
            else None
        )
        blocked = (
            normalize_domains(body.blocked_domains)
            if body.blocked_domains is not None
            else None
        )
        seed_urls = (
            normalize_seed_urls(body.seed_urls) if body.seed_urls is not None else None
        )
    except ValueError as exc:
        raise ApiError(422, "validation_error", str(exc)) from exc
    try:
        await repo.approve_plan_run(
            parsed,
            note=safe_note,
            expected_snapshot_hash=body.plan_snapshot_hash,
            edited_tasks=sanitized_tasks,
            allowed_domains=allowed,
            blocked_domains=blocked,
            seed_urls=seed_urls,
            seed_documents=body.seed_documents,
        )
    except RunNotFound as exc:
        raise ApiError(404, "not_found", "Run not found.") from exc
    except InvalidPlan as exc:
        raise ApiError(422, "invalid_plan", str(exc)) from exc
    except TransitionConflict as exc:
        message = str(exc)
        if message.startswith("Run "):
            message = "Plan approval is only allowed while the run is waiting for plan approval."
        raise ApiError(409, "invalid_transition", message) from exc
    run = await repo.get_run(parsed)
    return await _present_run_detail(repo, run, user=user)


@router.post("/runs/{run_id}/plan/replan")
async def replan_run(
    run_id: str,
    body: ReplanBody,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    repo = ResearchRepository(session)
    parsed = _parse_run_id(run_id)
    await _require_run_access(parsed, user)
    safe_note = await _guard_secondary_input(
        body.note, field_name="re-plan feedback", user=user
    )
    if not safe_note:
        raise ApiError(422, "validation_error", "Re-plan feedback cannot be empty.")
    try:
        await repo.replan_run(
            parsed,
            note=safe_note,
            expected_snapshot_hash=body.plan_snapshot_hash,
        )
    except RunNotFound as exc:
        raise ApiError(404, "not_found", "Run not found.") from exc
    except TransitionConflict as exc:
        message = str(exc)
        if message.startswith("Run "):
            message = "Re-planning is only allowed while the run is waiting for plan approval."
        raise ApiError(409, "invalid_transition", message) from exc
    run = await repo.get_run(parsed)
    return await _present_run_detail(repo, run, user=user)


async def _decide(
    session: AsyncSession,
    run_id: str,
    user: User,
    *,
    note: str,
    revise: bool,
    snapshot_hash: str | None = None,
    excluded_source_ids: list[str] | None = None,
    excluded_evidence_ids: list[str] | None = None,
    target_task_ids: list[str] | None = None,
) -> dict[str, object]:
    repo = ResearchRepository(session)
    parsed = _parse_run_id(run_id)
    await _require_run_access(parsed, user)
    try:
        if revise:
            await repo.revise_run(
                parsed,
                note,
                expected_snapshot_hash=snapshot_hash,
                target_task_ids=target_task_ids or (),
            )
        else:
            await repo.approve_run(
                parsed,
                note,
                expected_snapshot_hash=snapshot_hash,
                excluded_source_ids=excluded_source_ids or (),
                excluded_evidence_ids=excluded_evidence_ids or (),
            )
    except RunNotFound as exc:
        raise ApiError(404, "not_found", "Run not found.") from exc
    except InvalidApprovalDecision as exc:
        raise ApiError(422, "validation_error", str(exc)) from exc
    except TransitionConflict as exc:
        message = str(exc)
        if message.startswith("Run "):
            action = "Revise" if revise else "Approve"
            message = f"{action} is only allowed while the run is waiting for approval."
        raise ApiError(409, "invalid_transition", message) from exc
    run = await repo.get_run(parsed)
    return await _present_run_detail(repo, run, user=user)


async def _present_run_detail(
    repo: ResearchRepository,
    run: ResearchRun,
    *,
    user: User,
) -> dict[str, object]:
    approval, collected = await _run_views(repo, run)
    lineage_owner = user.id if user.role != "admin" else None
    parent_run = await repo.get_parent_run(run.parent_run_id, user_id=lineage_owner)
    follow_ups = await repo.list_follow_ups(run.id, user_id=lineage_owner)
    return present_run(
        run,
        source_count=await repo.count_sources(run.id),
        demo_mode=is_simulated_run(
            dict(run.configuration), server_demo_mode=get_settings().demo_mode
        ),
        approval=approval,
        collected=collected,
        retries=await repo.count_retries(run.id),
        parent_run=parent_run,
        follow_ups=follow_ups,
    )


async def _collected_view(repo: ResearchRepository, run_id: uuid.UUID) -> tuple[dict[str, object], list[str]]:
    tasks = await repo.list_tasks(run_id)
    sources = await repo.list_sources(run_id)
    evidence = await repo.list_evidence(run_id)
    critic = next((task for task in tasks if task.id == "critic"), None)
    if critic is None:
        critic = next((task for task in tasks if task.task_type == "critic"), None)
    unresolved: list[str] = []
    if critic is not None and isinstance(critic.output_json, dict):
        raw = critic.output_json.get("unresolved")
        if isinstance(raw, list):
            unresolved = [str(item) for item in raw]
    return collected_evidence(tasks, sources, evidence, unresolved=unresolved), unresolved


async def _run_views(
    repo: ResearchRepository, run: ResearchRun
) -> tuple[dict[str, object] | None, dict[str, object] | None]:
    approvals = await repo.list_approvals(run.id)
    tasks = await repo.list_tasks(run.id)
    sources = await repo.list_sources(run.id)
    evidence = await repo.list_evidence(run.id)
    critic = next((task for task in tasks if task.id == "critic"), None)
    if critic is None:
        critic = next((task for task in tasks if task.task_type == "critic"), None)
    unresolved: list[str] = []
    if critic is not None and isinstance(critic.output_json, dict):
        raw = critic.output_json.get("unresolved")
        if isinstance(raw, list):
            unresolved = [str(item) for item in raw]
    collected = collected_evidence(tasks, sources, evidence, unresolved=unresolved)
    approval: dict[str, object] | None = None
    if approvals:
        replan_count = sum(
            1
            for item in approvals
            if getattr(item, "gate_type", "evidence") == "plan"
            and item.status == "revised"
        )
        if run.status == "WAITING_PLAN_APPROVAL":
            chosen = next(
                (
                    item
                    for item in approvals
                    if getattr(item, "gate_type", "evidence") == "plan"
                    and item.status == "pending"
                ),
                None,
            ) or approvals[-1]
        else:
            pending_evidence = next(
                (
                    item
                    for item in approvals
                    if getattr(item, "gate_type", "evidence") == "evidence"
                    and item.status == "pending"
                ),
                None,
            )
            pending_any = next((item for item in approvals if item.status == "pending"), None)
            evidence_approvals = [
                item
                for item in approvals
                if getattr(item, "gate_type", "evidence") == "evidence"
            ]
            chosen = (
                pending_evidence
                or pending_any
                or (evidence_approvals[-1] if evidence_approvals else approvals[-1])
            )
        if getattr(chosen, "gate_type", "evidence") == "plan":
            approval = plan_approval_payload(
                chosen,
                tasks,
                run=run,
                replan_count=replan_count,
            )
        else:
            approval = approval_payload(chosen, unresolved, collected=collected)
    expose_collected = collected if (run.status == "FAILED" or has_collected_data(collected)) else None
    return approval, expose_collected


@router.get("/runs/{run_id}/collected/download")
async def download_collected(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
    format: Annotated[Literal["md", "markdown", "json"], Query()] = "md",
) -> Response:
    repo = ResearchRepository(session)
    parsed = _parse_run_id(run_id)
    run = await _require_run_access(parsed, user)
    collected, _unresolved = await _collected_view(repo, run.id)
    if format == "json":
        filename = f"axiom-{run.id}-collected.json"
        body = json.dumps(collected_export_payload(run, collected), indent=2)
        return Response(
            content=body,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    filename = f"axiom-{run.id}-collected.md"
    return Response(
        content=collected_markdown(run, collected),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/runs/{run_id}/report")
async def read_report(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    run, report, sources, approved = await _stored_report(session, run_id, user)
    repo = ResearchRepository(session)
    tasks = await repo.list_tasks(run.id)
    tool_calls = await repo.list_tool_calls(run.id)
    if approved is not None and approved.snapshot_evidence_ids is not None:
        evidence = await repo.list_evidence_by_ids(run.id, approved.snapshot_evidence_ids)
    else:
        evidence = await repo.list_evidence(run.id)
    lineage_owner = user.id if user.role != "admin" else None
    parent_run = await repo.get_parent_run(run.parent_run_id, user_id=lineage_owner)
    follow_ups = await repo.list_follow_ups(run.id, user_id=lineage_owner)
    return present_report(
        run,
        report,
        sources,
        tasks=tasks,
        evidence=evidence,
        tool_calls=tool_calls,
        approval=approved,
        parent_run=parent_run,
        follow_ups=follow_ups,
    )


@router.get("/runs/{run_id}/report/download")
async def download_report(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> Response:
    run, report, sources, _approved = await _stored_report(session, run_id, user)
    filename = f"axiom-{run.id}.md"
    return Response(
        content=render_export_markdown(report, sources),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/runs/{run_id}/share")
async def get_run_share(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> JSONResponse:
    parsed = _parse_run_id(run_id)
    run = await _require_run_access(parsed, user)
    repo = ResearchRepository(session)
    link = await repo.get_active_share_link(parsed)
    shareable = run.status == "COMPLETED" and run.final_report_id is not None
    return JSONResponse(
        content=present_share_status(parsed, link, shareable=shareable),
        headers={"Cache-Control": "no-store"},
    )


@router.post("/runs/{run_id}/share")
async def create_run_share(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
    body: CreateShareBody | None = None,
) -> JSONResponse:
    parsed = _parse_run_id(run_id)
    run = await _require_run_access(parsed, user)
    if run.status != "COMPLETED" or run.final_report_id is None:
        raise ApiError(
            409,
            "report_not_ready",
            "Only completed runs with a final report can be shared.",
        )
    report = await session.get(Report, run.final_report_id)
    if report is None:
        raise ApiError(
            409,
            "report_not_ready",
            "Only completed runs with a final report can be shared.",
        )
    repo = ResearchRepository(session)
    rotate = bool(body.rotate) if body is not None else False
    link, created = await repo.create_or_get_share_link(
        parsed,
        report.id,
        created_by_user_id=user.id,
        rotate=rotate,
    )
    return JSONResponse(
        status_code=201 if created else 200,
        content=present_share_status(parsed, link, shareable=True),
        headers={"Cache-Control": "no-store"},
    )


@router.delete("/runs/{run_id}/share")
async def revoke_run_share(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> JSONResponse:
    parsed = _parse_run_id(run_id)
    await _require_run_access(parsed, user)
    repo = ResearchRepository(session)
    revoked = await repo.revoke_share_link(parsed, revoked_by_user_id=user.id)
    revoked_at = (
        revoked.revoked_at.isoformat().replace("+00:00", "Z")
        if revoked is not None and revoked.revoked_at is not None
        else None
    )
    return JSONResponse(
        content={
            "runId": str(parsed),
            "active": False,
            "revoked": revoked is not None,
            "revokedAt": revoked_at,
        },
        headers={"Cache-Control": "no-store"},
    )


async def _stored_report(session: AsyncSession, run_id: str, user: User):
    repo = ResearchRepository(session)
    parsed = _parse_run_id(run_id)
    run = await _require_run_access(parsed, user)
    if run.final_report_id is None:
        raise ApiError(404, "not_found", "Report not found.")
    report = await session.get(Report, run.final_report_id)
    if report is None:
        raise ApiError(404, "not_found", "Report not found.")
    approved = await repo.get_approved_approval(parsed)
    if approved is not None and approved.snapshot_source_ids is not None:
        sources = await repo.list_sources_by_ids(parsed, approved.snapshot_source_ids)
    else:
        sources = await repo.list_sources(parsed)
    return run, report, sources, approved


async def _load_trace(
    session: AsyncSession, run_id: str, user: User
) -> tuple[ResearchRun, dict[str, object]]:
    repo = ResearchRepository(session)
    parsed = _parse_run_id(run_id)
    run = await _require_run_access(parsed, user)
    tasks = await repo.list_tasks(parsed)
    tool_calls = await repo.list_tool_calls(parsed)
    sources = await repo.list_sources(parsed)
    evidence = await repo.list_evidence(parsed)
    approvals = await repo.list_approvals(parsed)
    report = await session.get(Report, run.final_report_id) if run.final_report_id is not None else None
    return run, present_trace(run, tasks, tool_calls, sources, evidence, approvals, report)


@router.get("/runs/{run_id}/trace")
async def read_trace(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    _run, payload = await _load_trace(session, run_id, user)
    return payload


@router.get("/runs/{run_id}/trace/download")
async def download_trace(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> Response:
    run, payload = await _load_trace(session, run_id, user)
    filename = f"axiom-{run.id}-trace.json"
    body = json.dumps(payload, indent=2)
    return Response(
        content=body,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/runs/{run_id}/graph")
async def read_graph(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    repo = ResearchRepository(session)
    parsed = _parse_run_id(run_id)
    run = await _require_run_access(parsed, user)
    return present_graph(
        run,
        await repo.list_tasks(parsed),
        await repo.list_sources(parsed),
        await repo.list_evidence(parsed),
        tool_calls=await repo.list_tool_calls(parsed),
    )


@router.post("/runs/{run_id}/events-ticket")
async def create_run_events_ticket(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_user)],
) -> JSONResponse:
    parsed = _parse_run_id(run_id)
    await _require_run_access(parsed, user)
    raw_ticket, expires_in = await create_sse_ticket(
        session,
        user_id=user.id,
        run_id=parsed,
    )
    return JSONResponse(
        content={"ticket": raw_ticket, "expiresIn": expires_in},
        headers={"Cache-Control": "no-store"},
    )


@router.get("/runs/{run_id}/events")
async def read_events(
    run_id: str,
    request: Request,
    after: Annotated[int | None, Query()] = None,
    once: Annotated[bool, Query()] = False,
    ticket: Annotated[str | None, Query()] = None,
) -> StreamingResponse:
    maker = get_sessionmaker()
    settings = get_settings()

    if ticket is not None:
        try:
            parsed = uuid.UUID(run_id)
        except ValueError as exc:
            raise ApiError(
                401, "unauthorized", "Invalid or expired stream ticket."
            ) from exc
        async with maker() as auth_session:
            user = await consume_sse_ticket(
                auth_session, raw_ticket=ticket, run_id=parsed
            )
        if user is None:
            raise ApiError(401, "unauthorized", "Invalid or expired stream ticket.")
    else:
        raw_cookie = request.cookies.get(settings.session_cookie_name)
        async with maker() as auth_session:
            resolved = await resolve_session(auth_session, raw_cookie)
        if resolved is None:
            raise ApiError(401, "unauthorized", "Authentication required.")
        _, user = resolved
        parsed = _parse_run_id(run_id)

    await _require_run_access(parsed, user)
    header = request.headers.get("last-event-id")
    start = max(0, after or 0)
    if header:
        try:
            start = max(0, int(header))
        except ValueError:
            pass
    return StreamingResponse(
        frames(maker, parsed, start, heartbeat=HEARTBEAT_SECONDS, once=once),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
