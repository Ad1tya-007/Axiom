"""Admin-only telemetry and audit routes."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.auth.dependencies import require_admin
from app.core.config import get_settings
from app.guardrails.audit import (
    VALID_DECISIONS,
    VALID_LAYERS,
    VALID_MODES,
    GuardEventFilters,
    present_guard_event,
    query_guard_events,
    summarize_guard_events,
)
from app.persistence.models import User
from app.persistence.session import get_sessionmaker

router = APIRouter(prefix="/api/admin")


async def get_session() -> AsyncSession:
    maker = get_sessionmaker()
    async with maker() as session:
        yield session


def _encode_cursor(created_at: datetime, event_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{event_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(value: str) -> tuple[datetime, uuid.UUID]:
    try:
        decoded = base64.urlsafe_b64decode(value.encode()).decode()
        stamp, event_id = decoded.rsplit("|", 1)
        return datetime.fromisoformat(stamp), uuid.UUID(event_id)
    except (ValueError, UnicodeError) as exc:
        raise ApiError(422, "validation_error", "cursor is invalid.") from exc


def _build_filters(
    *,
    decision: str | None,
    layer: str | None,
    reason: str | None,
    mode: str | None,
    user_id: str | None,
    q: str | None,
    since_hours: int | None,
) -> GuardEventFilters:
    if decision is not None and decision not in VALID_DECISIONS:
        raise ApiError(
            422,
            "validation_error",
            f"Unsupported decision filter {decision!r}.",
        )
    if layer is not None and layer not in VALID_LAYERS:
        raise ApiError(
            422,
            "validation_error",
            f"Unsupported layer filter {layer!r}.",
        )
    if mode is not None and mode not in VALID_MODES:
        raise ApiError(
            422,
            "validation_error",
            f"Unsupported mode filter {mode!r}.",
        )
    parsed_user_id: uuid.UUID | None = None
    if user_id is not None and user_id.strip():
        try:
            parsed_user_id = uuid.UUID(user_id.strip())
        except ValueError as exc:
            raise ApiError(422, "validation_error", "userId must be a valid UUID.") from exc

    cleaned_reason = reason.strip() if reason and reason.strip() else None
    cleaned_query = q.strip()[:160] if q and q.strip() else None
    return GuardEventFilters(
        decision=decision,
        layer=layer,
        reason=cleaned_reason,
        mode=mode,
        user_id=parsed_user_id,
        query=cleaned_query,
        since_hours=since_hours,
    )


@router.get("/guard-events")
async def list_guard_events(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
    decision: Annotated[str | None, Query()] = None,
    layer: Annotated[str | None, Query()] = None,
    reason: Annotated[str | None, Query(max_length=64)] = None,
    mode: Annotated[str | None, Query()] = None,
    user_id: Annotated[str | None, Query(alias="userId")] = None,
    q: Annotated[str | None, Query(max_length=160)] = None,
    since_hours: Annotated[int | None, Query(alias="sinceHours", ge=1, le=2160)] = None,
) -> JSONResponse:
    before = _decode_cursor(cursor) if cursor else None
    filters = _build_filters(
        decision=decision,
        layer=layer,
        reason=reason,
        mode=mode,
        user_id=user_id,
        q=q,
        since_hours=since_hours,
    )
    rows, has_more = await query_guard_events(
        session,
        filters=filters,
        limit=limit,
        before=before,
    )
    summary = await summarize_guard_events(session, filters=filters)
    events = [
        present_guard_event(event, user_email=email, user_name=name)
        for event, email, name in rows
    ]
    next_cursor: str | None = None
    if has_more and rows:
        last_event = rows[-1][0]
        next_cursor = _encode_cursor(last_event.created_at, last_event.id)

    settings = get_settings()
    return JSONResponse(
        content={
            "events": events,
            "nextCursor": next_cursor,
            "summary": summary,
            "config": {
                "mode": settings.prompt_guard_mode,
                "failMode": settings.prompt_guard_fail_mode,
                "model": settings.prompt_guard_model,
                "auditDbEnabled": settings.prompt_guard_audit_db,
                "storePreviewEnabled": settings.prompt_guard_store_preview,
                "rateLimit": settings.run_create_rate_limit,
                "rateWindowSeconds": settings.run_create_rate_window_seconds,
            },
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get("/guard-events/export")
async def export_guard_events(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    limit: Annotated[int, Query(ge=1, le=5000)] = 1000,
    decision: Annotated[str | None, Query()] = None,
    layer: Annotated[str | None, Query()] = None,
    reason: Annotated[str | None, Query(max_length=64)] = None,
    mode: Annotated[str | None, Query()] = None,
    user_id: Annotated[str | None, Query(alias="userId")] = None,
    q: Annotated[str | None, Query(max_length=160)] = None,
    since_hours: Annotated[int | None, Query(alias="sinceHours", ge=1, le=2160)] = None,
) -> Response:
    filters = _build_filters(
        decision=decision,
        layer=layer,
        reason=reason,
        mode=mode,
        user_id=user_id,
        q=q,
        since_hours=since_hours,
    )
    rows, _has_more = await query_guard_events(
        session,
        filters=filters,
        limit=limit,
        before=None,
    )
    body = "".join(
        json.dumps(
            present_guard_event(event, user_email=email, user_name=name),
            sort_keys=True,
        )
        + "\n"
        for event, email, name in rows
    )
    return Response(
        content=body,
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": 'attachment; filename="axiom-guard-events.ndjson"',
            "Cache-Control": "no-store",
        },
    )
