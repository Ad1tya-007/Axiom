"""Public read-only shared provenance report endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.core.config import get_settings
from app.evaluation.runner import is_simulated_run
from app.persistence.models import Report, ReportShareLink, ResearchRun
from app.persistence.repositories import ResearchRepository, RunNotFound
from app.persistence.session import get_sessionmaker
from app.presenters.frontend import (
    export_report_filename,
    present_shared_report,
    render_export_markdown,
)

router = APIRouter(prefix="/api")

_PUBLIC_SHARE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
}


async def _get_session() -> AsyncSession:
    maker = get_sessionmaker()
    async with maker() as session:
        yield session


async def _resolve_shared_report(
    session: AsyncSession, raw_token: str
) -> tuple[ReportShareLink, ResearchRun, Report, ResearchRepository]:
    repo = ResearchRepository(session)
    link = await repo.get_active_share_link_by_token(raw_token)
    if link is None:
        raise ApiError(
            404,
            "not_found",
            "This shared report link is invalid or has been revoked.",
        )
    try:
        run = await repo.get_run(link.run_id)
    except RunNotFound as exc:
        raise ApiError(
            404,
            "not_found",
            "This shared report link is invalid or has been revoked.",
        ) from exc
    if run.status != "COMPLETED" or run.final_report_id is None:
        raise ApiError(
            404,
            "not_found",
            "This shared report link is invalid or has been revoked.",
        )
    report = await session.get(Report, link.report_id)
    if report is None or report.run_id != run.id:
        raise ApiError(
            404,
            "not_found",
            "This shared report link is invalid or has been revoked.",
        )
    return link, run, report, repo


@router.get("/share/{token}")
async def read_shared_report(
    token: str,
    session: Annotated[AsyncSession, Depends(_get_session)],
) -> JSONResponse:
    link, run, report, repo = await _resolve_shared_report(session, token)
    approved = await repo.get_approved_approval(run.id)
    if approved is not None and approved.snapshot_source_ids is not None:
        sources = await repo.list_sources_by_ids(run.id, approved.snapshot_source_ids)
    else:
        sources = await repo.list_sources(run.id)
    if approved is not None and approved.snapshot_evidence_ids is not None:
        evidence = await repo.list_evidence_by_ids(run.id, approved.snapshot_evidence_ids)
    else:
        evidence = await repo.list_evidence(run.id)
    tasks = await repo.list_tasks(run.id)
    tool_calls = await repo.list_tool_calls(run.id)
    demo_mode = is_simulated_run(
        dict(run.configuration), server_demo_mode=get_settings().demo_mode
    )
    payload = present_shared_report(
        link,
        run,
        report,
        sources,
        tasks=tasks,
        evidence=evidence,
        tool_calls=tool_calls,
        approval=approved,
        demo_mode=demo_mode,
    )
    return JSONResponse(content=payload, headers=_PUBLIC_SHARE_HEADERS)


@router.get("/share/{token}/download")
async def download_shared_report(
    token: str,
    session: Annotated[AsyncSession, Depends(_get_session)],
) -> Response:
    _link, run, report, repo = await _resolve_shared_report(session, token)
    approved = await repo.get_approved_approval(run.id)
    if approved is not None and approved.snapshot_source_ids is not None:
        sources = await repo.list_sources_by_ids(run.id, approved.snapshot_source_ids)
    else:
        sources = await repo.list_sources(run.id)
    title = str((report.structured_sections or {}).get("title") or "")
    filename = export_report_filename(title)
    return Response(
        content=render_export_markdown(report, sources),
        media_type="text/markdown; charset=utf-8",
        headers={
            **_PUBLIC_SHARE_HEADERS,
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )
