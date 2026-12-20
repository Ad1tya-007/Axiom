"""Privacy-safe persistence and admin queries for prompt guardrail audit events."""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import scrub_secrets
from app.persistence.models import PromptGuardEvent, User
from app.persistence.session import get_sessionmaker

_LOGGER = logging.getLogger("axiom.guardrails.audit")

PREVIEW_MAX_CHARS = 160
ERROR_MAX_CHARS = 300
_INVISIBLE_CHARS = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

VALID_DECISIONS = frozenset(
    {"allow", "reject", "shadow_reject", "error_reject", "error_allow"}
)
VALID_LAYERS = frozenset(
    {"rate_limit", "deterministic", "llm_gate", "secondary_input", "demo_skip"}
)
VALID_MODES = frozenset({"enforce", "shadow", "off"})


@dataclass(frozen=True)
class GuardEventRecord:
    user_id: uuid.UUID | None
    decision: str
    layer: str
    reason: str
    mode: str
    confidence: float | None
    model: str | None
    latency_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None
    prompt_sha256: str
    prompt_preview: str | None
    matched_rule: str | None = None
    error_summary: str | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class GuardEventFilters:
    decision: str | None = None
    layer: str | None = None
    reason: str | None = None
    mode: str | None = None
    user_id: uuid.UUID | None = None
    query: str | None = None
    since_hours: int | None = None


def sanitize_prompt_preview(prompt: str, *, store_preview: bool) -> str | None:
    """Return a secret-scrubbed, control-char-free 160-char preview or None."""

    if not store_preview:
        return None
    cleaned = _INVISIBLE_CHARS.sub("", scrub_secrets(prompt))
    collapsed = " ".join(cleaned.split()).strip()
    if not collapsed:
        return None
    return collapsed[:PREVIEW_MAX_CHARS]


def sanitize_error_summary(error: str | None) -> str | None:
    if not error:
        return None
    cleaned = _INVISIBLE_CHARS.sub("", scrub_secrets(error))
    collapsed = " ".join(cleaned.split()).strip()
    if not collapsed:
        return None
    return collapsed[:ERROR_MAX_CHARS]


def parse_optional_uuid(raw: object) -> uuid.UUID | None:
    if isinstance(raw, uuid.UUID):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return uuid.UUID(raw.strip())
    except ValueError:
        return None


def build_guard_event_record(
    *,
    user_id: object,
    decision: str,
    layer: str,
    reason: str,
    mode: str,
    confidence: float | None,
    model: str | None,
    latency_ms: int,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    prompt: str,
    store_preview: bool = True,
    matched_rule: str | None = None,
    error: str | None = None,
) -> GuardEventRecord:
    digest = hashlib.sha256(prompt.encode("utf-8", errors="replace")).hexdigest()
    normalized_mode = mode if mode in VALID_MODES else "enforce"
    bounded_confidence = (
        round(max(0.0, min(1.0, float(confidence))), 4)
        if confidence is not None
        else None
    )
    return GuardEventRecord(
        user_id=parse_optional_uuid(user_id),
        decision=decision[:32],
        layer=layer[:32],
        reason=reason[:64],
        mode=normalized_mode,
        confidence=bounded_confidence,
        model=model[:64] if model else None,
        latency_ms=max(0, int(latency_ms)),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        prompt_sha256=digest,
        prompt_preview=sanitize_prompt_preview(prompt, store_preview=store_preview),
        matched_rule=matched_rule[:128] if matched_rule else None,
        error_summary=sanitize_error_summary(error),
        created_at=datetime.now(UTC),
    )


async def persist_guard_event(
    record: GuardEventRecord,
    *,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
) -> uuid.UUID | None:
    """Persist one guardrail event in its own committed session; never raises."""

    maker = sessionmaker if sessionmaker is not None else get_sessionmaker()
    event_id = uuid.uuid4()
    row = PromptGuardEvent(
        id=event_id,
        user_id=record.user_id,
        decision=record.decision,
        layer=record.layer,
        reason=record.reason,
        mode=record.mode,
        confidence=(
            Decimal(f"{record.confidence:.4f}")
            if record.confidence is not None
            else None
        ),
        model=record.model,
        latency_ms=record.latency_ms,
        prompt_tokens=record.prompt_tokens,
        completion_tokens=record.completion_tokens,
        prompt_sha256=record.prompt_sha256,
        prompt_preview=record.prompt_preview,
        matched_rule=record.matched_rule,
        error_summary=record.error_summary,
        created_at=record.created_at or datetime.now(UTC),
    )
    try:
        async with maker() as session:
            session.add(row)
            await session.commit()
        return event_id
    except Exception as exc:
        _LOGGER.warning(
            "prompt_guard.audit_persist_failed",
            extra={
                "fields": {
                    "event": "prompt_guard.audit_persist_failed",
                    "error": sanitize_error_summary(str(exc)),
                }
            },
        )
        return None


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _filter_clauses(filters: GuardEventFilters) -> list[Any]:
    clauses: list[Any] = []
    if filters.decision:
        clauses.append(PromptGuardEvent.decision == filters.decision)
    if filters.layer:
        clauses.append(PromptGuardEvent.layer == filters.layer)
    if filters.reason:
        clauses.append(PromptGuardEvent.reason == filters.reason)
    if filters.mode:
        clauses.append(PromptGuardEvent.mode == filters.mode)
    if filters.user_id is not None:
        clauses.append(PromptGuardEvent.user_id == filters.user_id)
    if filters.since_hours is not None:
        cutoff = datetime.now(UTC) - timedelta(hours=filters.since_hours)
        clauses.append(PromptGuardEvent.created_at >= cutoff)
    if filters.query and filters.query.strip():
        needle = f"%{_escape_like(filters.query.strip())}%"
        clauses.append(
            or_(
                PromptGuardEvent.prompt_preview.ilike(needle, escape="\\"),
                PromptGuardEvent.prompt_sha256.ilike(needle, escape="\\"),
                PromptGuardEvent.reason.ilike(needle, escape="\\"),
                PromptGuardEvent.matched_rule.ilike(needle, escape="\\"),
                User.email.ilike(needle, escape="\\"),
            )
        )
    return clauses


def present_guard_event(
    event: PromptGuardEvent,
    *,
    user_email: str | None = None,
    user_name: str | None = None,
) -> dict[str, object]:
    return {
        "id": str(event.id),
        "createdAt": event.created_at.isoformat(),
        "userId": str(event.user_id) if event.user_id is not None else None,
        "userEmail": user_email,
        "userName": user_name,
        "decision": event.decision,
        "layer": event.layer,
        "reason": event.reason,
        "mode": event.mode,
        "confidence": float(event.confidence) if event.confidence is not None else None,
        "model": event.model,
        "latencyMs": event.latency_ms,
        "promptTokens": event.prompt_tokens,
        "completionTokens": event.completion_tokens,
        "promptSha256": event.prompt_sha256,
        "promptPreview": event.prompt_preview,
        "matchedRule": event.matched_rule,
        "errorSummary": event.error_summary,
    }


async def query_guard_events(
    session: AsyncSession,
    *,
    filters: GuardEventFilters,
    limit: int,
    before: tuple[datetime, uuid.UUID] | None = None,
) -> tuple[list[tuple[PromptGuardEvent, str | None, str | None]], bool]:
    """Return up to ``limit`` rows plus ``has_more`` ordered newest-first."""

    clauses = _filter_clauses(filters)
    stmt = (
        select(PromptGuardEvent, User.email, User.name)
        .outerjoin(User, PromptGuardEvent.user_id == User.id)
    )
    if clauses:
        stmt = stmt.where(*clauses)
    if before is not None:
        stmt = stmt.where(
            tuple_(PromptGuardEvent.created_at, PromptGuardEvent.id) < before
        )
    stmt = stmt.order_by(
        PromptGuardEvent.created_at.desc(),
        PromptGuardEvent.id.desc(),
    ).limit(limit + 1)

    rows = list((await session.execute(stmt)).all())
    has_more = len(rows) > limit
    page = [(event, email, name) for event, email, name in rows[:limit]]
    return page, has_more


async def summarize_guard_events(
    session: AsyncSession,
    *,
    filters: GuardEventFilters,
) -> dict[str, object]:
    """Compute aggregate counts and breakdowns for the active filter set."""

    clauses = _filter_clauses(filters)

    base = select(PromptGuardEvent).outerjoin(User, PromptGuardEvent.user_id == User.id)
    if clauses:
        base = base.where(*clauses)
    filtered_ids = base.with_only_columns(PromptGuardEvent.id).subquery()

    totals_stmt = select(
        func.count(PromptGuardEvent.id),
        func.avg(PromptGuardEvent.latency_ms),
    ).where(PromptGuardEvent.id.in_(select(filtered_ids.c.id)))
    total_row = (await session.execute(totals_stmt)).one()
    total_events = int(total_row[0] or 0)
    avg_latency_ms = int(round(float(total_row[1]))) if total_row[1] is not None else 0

    decision_stmt = (
        select(PromptGuardEvent.decision, func.count(PromptGuardEvent.id))
        .where(PromptGuardEvent.id.in_(select(filtered_ids.c.id)))
        .group_by(PromptGuardEvent.decision)
    )
    by_decision = {
        str(decision): int(count)
        for decision, count in (await session.execute(decision_stmt)).all()
    }

    reason_stmt = (
        select(PromptGuardEvent.reason, func.count(PromptGuardEvent.id))
        .where(PromptGuardEvent.id.in_(select(filtered_ids.c.id)))
        .group_by(PromptGuardEvent.reason)
        .order_by(func.count(PromptGuardEvent.id).desc(), PromptGuardEvent.reason.asc())
        .limit(8)
    )
    top_reasons = [
        {"reason": str(reason), "count": int(count)}
        for reason, count in (await session.execute(reason_stmt)).all()
    ]

    layer_stmt = (
        select(PromptGuardEvent.layer, func.count(PromptGuardEvent.id))
        .where(PromptGuardEvent.id.in_(select(filtered_ids.c.id)))
        .group_by(PromptGuardEvent.layer)
        .order_by(func.count(PromptGuardEvent.id).desc(), PromptGuardEvent.layer.asc())
    )
    by_layer = [
        {"layer": str(layer), "count": int(count)}
        for layer, count in (await session.execute(layer_stmt)).all()
    ]

    return {
        "totalEvents": total_events,
        "allowedCount": by_decision.get("allow", 0),
        "rejectedCount": by_decision.get("reject", 0),
        "shadowRejectedCount": by_decision.get("shadow_reject", 0),
        "errorCount": by_decision.get("error_reject", 0)
        + by_decision.get("error_allow", 0),
        "avgLatencyMs": avg_latency_ms,
        "topReasons": top_reasons,
        "byLayer": by_layer,
    }
