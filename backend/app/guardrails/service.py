"""Pre-run prompt guardrail orchestrator (rate limit -> Layer 1 -> Layer 2)."""

from __future__ import annotations

import hashlib
import logging
import time
from typing import Protocol

from app.api.errors import ApiError
from app.auth.rate_limit import SlidingWindowRateLimiter, run_create_rate_limiter
from app.core.config import Settings, get_settings
from app.core.logging import scrub_secrets, setup_logging
from app.guardrails.classifier import (
    LlmPromptClassifier,
    PromptClassifier,
    PromptGuardUnavailableError,
)
from app.guardrails.deterministic import check_prompt_deterministic, normalize_prompt
from app.observability.tracing import span

_LOGGER = logging.getLogger("axiom.guardrails")
_PREVIEW_MAX_CHARS = 160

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
) -> str:
    """Validate a new run prompt before DB insertion. Returns normalized prompt."""

    current = settings if settings is not None else get_settings()
    limiter = rate_limiter if rate_limiter is not None else run_create_rate_limiter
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
            _log_verdict(
                user_id=str(user.id),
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
            _log_verdict(
                user_id=str(user.id),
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

        # 3. Layer 2: Lightweight async LLM input gate.
        # In demo mode without an injected classifier, skip network sockets cleanly.
        if current.demo_mode and classifier is None:
            _log_verdict(
                user_id=str(user.id),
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
            _log_verdict(
                user_id=str(user.id),
                decision="error_reject" if (fail_closed and mode == "enforce") else "error_allow",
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
            _log_verdict(
                user_id=str(user.id),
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

        _log_verdict(
            user_id=str(user.id),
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


def _log_verdict(
    *,
    user_id: str,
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
    setup_logging()
    scrubbed = " ".join(scrub_secrets(prompt).split())
    preview = scrubbed[:_PREVIEW_MAX_CHARS]
    digest = hashlib.sha256(prompt.encode("utf-8", errors="replace")).hexdigest()
    fields: dict[str, object] = {
        "event": "prompt_guard.verdict",
        "user_id": user_id,
        "decision": decision,
        "layer": layer,
        "reason": reason,
        "confidence": round(confidence, 4) if confidence is not None else None,
        "model": model,
        "latency_ms": latency_ms,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "prompt_sha256": digest,
        "prompt_preview": preview,
        "mode": mode,
    }
    if matched_rule:
        fields["matched_rule"] = matched_rule
    if error:
        fields["error"] = scrub_secrets(error)[:300]
    if decision.startswith("error"):
        _LOGGER.warning("prompt_guard.verdict", extra={"fields": fields})
    else:
        _LOGGER.info("prompt_guard.verdict", extra={"fields": fields})


def _elapsed(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))
