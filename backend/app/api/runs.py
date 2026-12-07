"""Create and read runs. Planning happens in the worker, not here."""

from __future__ import annotations

import base64
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.core.config import get_settings
from app.domain.schemas import CreateRunRequest
from app.persistence.repositories import ResearchRepository, RunNotFound
from app.persistence.session import get_sessionmaker
from app.presenters.frontend import present_graph, present_run

router = APIRouter(prefix="/api")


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


@router.post("/runs")
async def create_run(
    body: CreateRunRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> JSONResponse:
    repo = ResearchRepository(session)
    run = await repo.create_run(question=body.question, configuration=body.config.model_dump())
    payload = present_run(run, source_count=0, demo_mode=get_settings().demo_mode)
    return JSONResponse(status_code=201, content=payload)


@router.get("/runs")
async def list_runs(
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> dict[str, object]:
    before = _decode_cursor(cursor) if cursor else None
    repo = ResearchRepository(session)
    rows = await repo.list_runs(limit=limit + 1, before=before)
    page = rows[:limit]
    demo_mode = get_settings().demo_mode
    runs = []
    for run in page:
        runs.append(
            present_run(run, source_count=await repo.count_sources(run.id), demo_mode=demo_mode)
        )
    next_cursor = None
    if len(rows) > limit and page:
        last = page[-1]
        next_cursor = _encode_cursor(last.created_at, last.id)
    return {"runs": runs, "nextCursor": next_cursor}


@router.get("/runs/{run_id}")
async def read_run(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, object]:
    repo = ResearchRepository(session)
    try:
        run = await repo.get_run(_parse_run_id(run_id))
    except RunNotFound as exc:
        raise ApiError(404, "not_found", "Run not found.") from exc
    return present_run(
        run,
        source_count=await repo.count_sources(run.id),
        demo_mode=get_settings().demo_mode,
    )


@router.get("/runs/{run_id}/graph")
async def read_graph(
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, object]:
    repo = ResearchRepository(session)
    parsed = _parse_run_id(run_id)
    try:
        run = await repo.get_run(parsed)
    except RunNotFound as exc:
        raise ApiError(404, "not_found", "Run not found.") from exc
    return present_graph(
        run,
        await repo.list_tasks(parsed),
        await repo.list_sources(parsed),
        await repo.list_evidence(parsed),
    )
