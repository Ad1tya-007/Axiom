"""Pre-run prompt guardrail orchestrator (rate limit -> Layer 1 -> Layer 2)."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from app.api.errors import ApiError
from app.auth.rate_limit import SlidingWindowRateLimiter, run_create_rate_limiter
from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.guardrails.audit import (
    GuardEventRecord,
    build_guard_event_record,
    persist_guard_event,
)
from app.guardrails.classifier import (
    LlmPromptClassifier,
    PromptClassifier,
    PromptGuardUnavailableError,
)
from app.guardrails.deterministic import check_prompt_deterministic, normalize_prompt
from app.observability.tracing import span

_LOGGER = logging.getLogger("axiom.guardrails")

GuardAuditWriter = Callable[[GuardEventRecord], Awaitable[object]]

_DEFAULT_REJECTION_MESSAGES: dict[str, str] = {
    "prompt_injection": (
        "This submission looks like an attempt to override agent instructions "
        "rather than a research question."
    ),
    "abusive_or_harmful": (
        "Axiom cannot run research on abusive or harmful requests."
    ),
    "random_statement": (
        "This looks like a casual statement rather than a research question. "
        "Try phrasing what you want to investigate."
    ),
    "gibberish": "Please enter a clear research question in plain text.",
    "non_research_chat": (
        "Axiom is designed for multi-source web research rather than casual chat or creative prompts."
    ),
    "too_vague": (
        "This prompt is too broad or underspecified for a focused research plan. "
        "Try narrowing the topic or using the suggested question."
    ),
}


class _UserLike(Protocol):
    id: object
    role: str


async def evaluate_run_prompt(
    raw_question: str,
    *,
    user: _UserLike,
    settings: Settings | None = None,
    classifier: PromptClassifier | None = None,
    rate_limiter: SlidingWindowRateLimiter | None = None,
    persist_audit: bool = False,
    audit_writer: GuardAuditWriter | None = None,
    pre_llm_check: Callable[[], Awaitable[None]] | None = None,
) -> str:
    """Validate a new run prompt before DB insertion. Returns normalized prompt."""

    current = settings if settings is not None else get_settings()
    limiter = rate_limiter if rate_limiter is not None else run_create_rate_limiter
    writer = _resolve_writer(
        current,
        persist_audit=persist_audit,
        audit_writer=audit_writer,
    )
    started = time.perf_counter()

    # 1. Per-user rate limiting (admins exempt; bypassed in demo mode for local testing).
    if (
        not current.demo_mode
        and getattr(user, "role", "user") != "admin"
        and current.run_create_rate_limit > 0
    ):
        allowed, retry_after = limiter.check_and_record(
            f"runs:create:{user.id}",
            limit=current.run_create_rate_limit,
            window_seconds=current.run_create_rate_window_seconds,
        )
        if not allowed:
            await _record_verdict(
                writer=writer,
                store_preview=current.prompt_guard_store_preview,
                user_id=user.id,
                decision="reject",
                layer="rate_limit",
                reason="rate_limited",
                confidence=1.0,
                model=None,
                latency_ms=_elapsed(started),
                prompt_tokens=None,
                completion_tokens=None,
                prompt=raw_question,
                mode=current.prompt_guard_mode,
            )
            raise ApiError(
                429,
                "rate_limited",
                f"Too many research runs started recently. Please wait {retry_after} seconds before trying again.",
                details={
                    "layer": "rate_limit",
                    "reason": "rate_limited",
                    "retryAfter": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )

    mode = current.prompt_guard_mode
    if mode == "off":
        normalized = normalize_prompt(raw_question)
        if not normalized:
            await _record_verdict(
                writer=writer,
                store_preview=current.prompt_guard_store_preview,
                user_id=user.id,
                decision="reject",
                layer="deterministic",
                reason="empty_prompt",
                confidence=1.0,
                model=None,
                latency_ms=_elapsed(started),
                prompt_tokens=None,
                completion_tokens=None,
                prompt=raw_question,
                mode=mode,
            )
            raise ApiError(
                422,
                "prompt_rejected",
                "Enter a research question before starting a run.",
                details={"layer": "deterministic", "reason": "empty_prompt"},
            )
        return normalized

    with span("guardrails.evaluate", user_id=str(user.id), mode=mode):
        # 2. Layer 1: Deterministic fast reject.
        det = check_prompt_deterministic(raw_question)
        if not det.allowed:
            await _record_verdict(
                writer=writer,
                store_preview=current.prompt_guard_store_preview,
                user_id=user.id,
                decision="shadow_reject" if mode == "shadow" else "reject",
                layer="deterministic",
                reason=det.reason or "invalid_prompt",
                confidence=1.0,
                model=None,
                latency_ms=_elapsed(started),
                prompt_tokens=None,
                completion_tokens=None,
                prompt=raw_question,
                mode=mode,
                matched_rule=det.matched_rule,
            )
            if mode == "enforce":
                raise ApiError(
                    422,
                    "prompt_rejected",
                    det.message,
                    details={
                        "layer": "deterministic",
                        "reason": det.reason or "invalid_prompt",
                        "suggestion": det.suggestion,
                    },
                )
            return det.normalized or raw_question.strip()

        normalized = det.normalized

        # Optional entitlement pre-check before spending Layer 2 OpenAI tokens.
        if pre_llm_check is not None:
            await pre_llm_check()

        # 3. Layer 2: Lightweight async LLM input gate.
        # In demo mode without an injected classifier, skip network sockets cleanly.
        if current.demo_mode and classifier is None:
            await _record_verdict(
                writer=writer,
                store_preview=current.prompt_guard_store_preview,
                user_id=user.id,
                decision="allow",
                layer="demo_skip",
                reason="demo_mode",
                confidence=None,
                model=None,
                latency_ms=_elapsed(started),
                prompt_tokens=None,
                completion_tokens=None,
                prompt=normalized,
                mode=mode,
            )
            return normalized

        gate = classifier if classifier is not None else LlmPromptClassifier(current)
        try:
            outcome = await gate.classify(normalized)
        except PromptGuardUnavailableError as exc:
            fail_closed = current.prompt_guard_fail_mode != "fail_open"
            await _record_verdict(
                writer=writer,
                store_preview=current.prompt_guard_store_preview,
                user_id=user.id,
                decision=(
                    "error_reject" if (fail_closed and mode == "enforce") else "error_allow"
                ),
                layer="llm_gate",
                reason="classifier_unavailable",
                confidence=None,
                model=current.prompt_guard_model,
                latency_ms=_elapsed(started),
                prompt_tokens=None,
                completion_tokens=None,
                prompt=normalized,
                mode=mode,
                error=str(exc),
            )
            if mode == "enforce" and fail_closed:
                raise ApiError(
                    503,
                    "prompt_guard_unavailable",
                    "Unable to validate your research prompt right now. Please try again in a moment.",
                    details={
                        "layer": "llm_gate",
                        "reason": "classifier_unavailable",
                    },
                ) from None
            return normalized

        if outcome.effective_decision == "reject":
            await _record_verdict(
                writer=writer,
                store_preview=current.prompt_guard_store_preview,
                user_id=user.id,
                decision="shadow_reject" if mode == "shadow" else "reject",
                layer="llm_gate",
                reason=outcome.reason,
                confidence=outcome.verdict.confidence,
                model=outcome.model,
                latency_ms=outcome.latency_ms,
                prompt_tokens=outcome.prompt_tokens,
                completion_tokens=outcome.completion_tokens,
                prompt=normalized,
                mode=mode,
            )
            if mode == "enforce":
                message = (
                    outcome.verdict.user_message
                    or _DEFAULT_REJECTION_MESSAGES.get(
                        outcome.reason,
                        "Please enter a clear research question before starting a run.",
                    )
                )
                raise ApiError(
                    422,
                    "prompt_rejected",
                    message,
                    details={
                        "layer": "llm_gate",
                        "reason": outcome.reason,
                        "suggestion": outcome.verdict.suggested_rewrite,
                    },
                )
            return normalized

        await _record_verdict(
            writer=writer,
            store_preview=current.prompt_guard_store_preview,
            user_id=user.id,
            decision="allow",
            layer="llm_gate",
            reason=outcome.reason,
            confidence=outcome.verdict.confidence,
            model=outcome.model,
            latency_ms=outcome.latency_ms,
            prompt_tokens=outcome.prompt_tokens,
            completion_tokens=outcome.completion_tokens,
            prompt=normalized,
            mode=mode,
        )
        return normalized


async def record_secondary_input_rejection(
    raw_text: str,
    *,
    field_name: str,
    user: _UserLike,
    settings: Settings | None = None,
    persist_audit: bool = True,
    audit_writer: GuardAuditWriter | None = None,
) -> None:
    """Log and optionally persist a Layer 3 secondary-input injection block."""

    current = settings if settings is not None else get_settings()
    writer = _resolve_writer(
        current,
        persist_audit=persist_audit,
        audit_writer=audit_writer,
    )
    await _record_verdict(
        writer=writer,
        store_preview=current.prompt_guard_store_preview,
        user_id=user.id,
        decision="reject",
        layer="secondary_input",
        reason="prompt_injection",
        confidence=1.0,
        model=None,
        latency_ms=0,
        prompt_tokens=None,
        completion_tokens=None,
        prompt=raw_text,
        mode=current.prompt_guard_mode,
        matched_rule=f"secondary:{field_name}",
    )


def _resolve_writer(
    settings: Settings,
    *,
    persist_audit: bool,
    audit_writer: GuardAuditWriter | None,
) -> GuardAuditWriter | None:
    if audit_writer is not None:
        return audit_writer
    if persist_audit and settings.prompt_guard_audit_db:
        return persist_guard_event
    return None


async def _record_verdict(
    *,
    writer: GuardAuditWriter | None,
    store_preview: bool,
    user_id: object,
    decision: str,
    layer: str,
    reason: str,
    confidence: float | None,
    model: str | None,
    latency_ms: int,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    prompt: str,
    mode: str,
    matched_rule: str | None = None,
    error: str | None = None,
) -> None:
    record = build_guard_event_record(
        user_id=user_id,
        decision=decision,
        layer=layer,
        reason=reason,
        mode=mode,
        confidence=confidence,
        model=model,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        prompt=prompt,
        store_preview=store_preview,
        matched_rule=matched_rule,
        error=error,
    )
    _log_record(record, raw_user_id=str(user_id))
    if writer is not None:
        await writer(record)


def _log_record(record: GuardEventRecord, *, raw_user_id: str) -> None:
    setup_logging()
    fields: dict[str, object] = {
        "event": "prompt_guard.verdict",
        "user_id": str(record.user_id) if record.user_id is not None else raw_user_id,
        "decision": record.decision,
        "layer": record.layer,
        "reason": record.reason,
        "confidence": record.confidence,
        "model": record.model,
        "latency_ms": record.latency_ms,
        "prompt_tokens": record.prompt_tokens,
        "completion_tokens": record.completion_tokens,
        "prompt_sha256": record.prompt_sha256,
        "prompt_preview": record.prompt_preview,
        "mode": record.mode,
    }
    if record.matched_rule:
        fields["matched_rule"] = record.matched_rule
    if record.error_summary:
        fields["error"] = record.error_summary
    if record.decision.startswith("error"):
        _LOGGER.warning("prompt_guard.verdict", extra={"fields": fields})
    else:
        _LOGGER.info("prompt_guard.verdict", extra={"fields": fields})


def _elapsed(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))
